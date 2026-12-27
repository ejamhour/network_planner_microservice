"""Reusable stage adapters bound to an explicit planner namespace.

Graph, Cell and Mesh register sibling routers; no planner calls another planner's
API. Algorithm selection and planner result enrichment stay in execution.py.
"""
import sqlite3
from cisei_lib.project_io.failure_inputs import FailureScenario
from typing import Literal
from fastapi import APIRouter, Depends, Request, HTTPException, Header
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool
from app.routes_projects import authorized_project
from app.feature_cache import FeatureCache
from app.planning_support import metric_geo
from app.planning_support import MetricComputeBody, SolveBody, _metrics_response
from cisei_lib.project_io.diagnostics import ProjectValidationError
from cisei_lib.project_io.planning_results import load_planning_result
from .guards import execution_prerequisite, operation_failure
from .execution import compute_metrics as compute_execution_metrics, solve_execution, solution_payload, metric_progress
from .operation_delivery import run_project_operation


class MetricBody(MetricComputeBody):
    complete_static_metrics: bool = False
    feature_group: Literal["full", "terrain_propagation"] = "full"
    feature_cache_name: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
    model_config = ConfigDict(extra="forbid")
    include_features: Literal[False] = False
    bidirectional: bool | None = None


class InputBody(MetricBody):
    placement_level: int | None = Field(default=None, ge=0, strict=True)
    edge_metrics: None = None
    complete_static_metrics: Literal[False] = False


class NetworkSolveBody(SolveBody):
    model_config = ConfigDict(extra="forbid")


class PathEvaluationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path_metric: str = Field(default="max_load_weighted_path", min_length=1, max_length=100000)
    network_metric: str = Field(default="default_network", min_length=1, max_length=100000)

    @field_validator("path_metric", "network_metric")
    @classmethod
    def safe_metric_reference(cls, value):
        import re
        if not any(token in value for token in ("\n", "=", "{")) and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", value):
            raise ValueError("Use a metric resource name or an inline metric specification, not a file path.")
        return value



class FailureFileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str


class ScenarioGenerationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: Literal["legacy", "links", "interfaces", "devices"] = "legacy"
    simultaneous_failures: int = Field(default=1, ge=1, strict=True)
    include_internal: bool = False


class SimulationBody(PathEvaluationBody):
    failure_metric: str = Field(default="weighted_disconnection", min_length=1, max_length=100000)

    @field_validator("failure_metric")
    @classmethod
    def safe_failure_reference(cls, value):
        return cls.safe_metric_reference(value)

    scenarios: list[FailureScenario | list[tuple[str, str]]]


class FailurePathsBody(PathEvaluationBody):
    failed_links: list[tuple[str, str]]


def _comparison_graph(store, identity, active, level, planner):
    """Evaluate the same link set using an isolated compilation at a cutoff."""
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from cisei_lib.planners import GraphPlanner
    from cisei_lib.project_io.compiled_scenario import build_scenario, load_compiled_scenario
    from cisei_lib.project_io.project_operations import _locked_inputs

    with _locked_inputs(store, identity) as (folder, _, inputs), TemporaryDirectory() as work:
        if inputs != active:
            raise ValueError("Project changed before comparison")
        path = build_scenario(folder, destination=Path(work) / "compiled_scenario.json",
                              placement_level=level)
        graph = GraphPlanner(load_compiled_scenario(path))
        graph.set_candidate_edges(planner.candidate_edges, attrs_by_edge=planner.candidate_edge_attrs)
        return graph


def execution_router(planner_kind):
    """Register the same stage protocol for an explicitly supported planner."""
    if planner_kind not in {"graph", "cell", "mesh"}:
        raise ValueError("Unsupported network execution adapter")
    router = APIRouter(tags=[f"project {planner_kind} execution"])

    @router.post("/features/extract")
    @router.post("/metrics/prepare")
    async def preview_inputs(request: Request, body: InputBody,
                             x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
                             authorized=Depends(authorized_project)):
        store, identity, _ = authorized
        runtime = request.app.state.runtime
        pid = identity["project_id"]
        prepare = request.url.path.endswith("/metrics/prepare")
        suffix = "metrics/prepare" if prepare else "features/extract"
        stage = f"{planner_kind}_metric_inputs" if prepare else f"{planner_kind}_features"

        async def action():
            issue = await execution_prerequisite(runtime, store, identity, planner_kind=planner_kind)
            if issue:
                return operation_failure(issue, stage=stage)
            planner = runtime.planning_planners[pid]
            mesh = runtime.mesh_planners.get(pid) if planner_kind == "mesh" else None
            start = body.batch_offset
            edges = planner.candidate_edges[start:None if body.batch_size is None else start + body.batch_size]
            try:
                if body.placement_level is not None:
                    if not prepare:
                        raise ValueError("placement_level requires metrics/prepare")
                    planner = await run_in_threadpool(_comparison_graph, store, identity,
                        runtime.active_project, body.placement_level, planner)
                geo = metric_geo(runtime, runtime.feature_caches.setdefault(pid, FeatureCache()), body)
                operation = planner.prepare_metric_inputs if prepare else planner.extract_features
                records = await operation(geo, edges,
                    bidirectional=planner_kind == "mesh" if body.bidirectional is None else body.bidirectional,
                    assume_symmetric_features=(mesh.assume_symmetric_features if mesh else False)
                        if body.assume_symmetric_features is None else body.assume_symmetric_features)
            except (ValueError, KeyError, TypeError) as exc:
                return operation_failure(("input_preparation_failed", str(exc)), stage=stage)
            total = len(planner.candidate_edges)
            end = start + len(edges)
            return {"status": "OK", "kind": "json", "data": {
                "valid": True, "stage": stage, "issues": [], **runtime.active_project,
                "complete": end >= total, "batch": {"offset": start, "total": total,
                    "next_offset": end if end < total else None},
                "records": [{"src": a, "dst": b, **record} for (a, b), record in records.items()]}}

        return await run_project_operation(runtime, store, identity, x_operation_id,
            {"method": "POST", "path": f"/projects/{pid}/{planner_kind}/{suffix}",
             "body": body.model_dump(mode="json")}, action, stage=stage,
            capture_planning=body.placement_level is None)

    @router.post("/metrics/compute")
    async def compute_metrics(request: Request, body: MetricBody,
                              x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
                              authorized=Depends(authorized_project)):
        store, identity, _ = authorized
        runtime = request.app.state.runtime
        async def action():
            issue = await execution_prerequisite(runtime, store, identity, planner_kind=planner_kind)
            if issue:
                return operation_failure(issue, stage=f"{planner_kind}_metrics")
            try:
                mesh = runtime.mesh_planners.get(identity["project_id"]) if planner_kind == "mesh" else None
                effective = body.model_copy(update={
                    "bidirectional": planner_kind == "mesh" if body.bidirectional is None else body.bidirectional,
                    "assume_symmetric_features": (mesh.assume_symmetric_features if mesh else False)
                        if body.assume_symmetric_features is None else body.assume_symmetric_features})
                data = await compute_execution_metrics(runtime, identity["project_id"], effective)
            except (ValueError, KeyError, TypeError) as exc:
                return operation_failure(("metric_computation_failed", str(exc)), stage=f"{planner_kind}_metrics")
            return {"status": "OK", "kind": "json", "data": {
                "valid": True, "stage": f"{planner_kind}_metrics", "issues": [], **runtime.active_project, **data}}
        return await run_project_operation(runtime, store, identity, x_operation_id,
            {"method": "POST", "path": f"/projects/{identity['project_id']}/{planner_kind}/metrics/compute",
             "body": body.model_dump(mode="json")}, action, stage=f"{planner_kind}_metrics")


    @router.get("/metrics")
    async def get_metrics(request: Request, authorized=Depends(authorized_project)):
        store, identity, _ = authorized
        runtime = request.app.state.runtime
        async with runtime.project_lock:
            issue = await execution_prerequisite(runtime, store, identity, planner_kind=planner_kind, stage="get_metrics")
            if issue:
                return operation_failure(issue, stage=f"{planner_kind}_metrics")
            state = runtime.planning_runs.get(identity["project_id"])
            data = await run_in_threadpool(_metrics_response, runtime.planning_planners[identity["project_id"]], include_features=False)
            data["data"].update(valid=True, stage=f"{planner_kind}_metrics", issues=[], complete=state.metrics_ready, **runtime.active_project)
            progress = metric_progress(state, len(runtime.planning_planners[identity["project_id"]].candidate_edges))
            if progress is not None:
                data["data"]["batch"] = progress
            if state.metric_reuse_summary is not None:
                data['data']['metric_reuse'] = state.metric_reuse_summary
            return data


    @router.post("/solution/solve")
    async def solve(request: Request, body: NetworkSolveBody,
                    x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
                    authorized=Depends(authorized_project)):
        store, identity, _ = authorized
        runtime = request.app.state.runtime
        async def action():
            issue = await execution_prerequisite(runtime, store, identity, planner_kind=planner_kind, stage="solve")
            if issue:
                return operation_failure(issue, stage=f"{planner_kind}_solve")
            try:
                data = await run_in_threadpool(solve_execution, runtime, store, identity, body, planner_kind=planner_kind)
            except ProjectValidationError as exc:
                return {"status": "OK", "kind": "json", "data": exc.to_dict()}
            except (ValueError, KeyError, TypeError) as exc:
                return operation_failure((f"{planner_kind}_solve_failed", str(exc)), stage=f"{planner_kind}_solve")
            except (OSError, sqlite3.Error) as exc:
                raise HTTPException(500, detail={"code": "project_storage_error",
                    "message": "Could not persist the planning result. Previous output was preserved."}) from exc
            return {"status": "OK", "kind": "json", "data": {
                "valid": True, "stage": f"{planner_kind}_solve", "issues": [], **runtime.active_project, **data}}
        return await run_project_operation(runtime, store, identity, x_operation_id,
            {"method": "POST", "path": f"/projects/{identity['project_id']}/{planner_kind}/solution/solve",
             "body": body.model_dump(mode="json")}, action, stage=f"{planner_kind}_solve")


    @router.get("/solution")
    async def get_solution(request: Request, authorized=Depends(authorized_project)):
        store, identity, _ = authorized
        runtime = request.app.state.runtime
        async with runtime.project_lock:
            issue = await execution_prerequisite(runtime, store, identity, planner_kind=planner_kind, stage="get_solution")
            if issue:
                return operation_failure(issue, stage=f"{planner_kind}_solution")
            state = runtime.planning_runs.get(identity["project_id"])
            report = await run_in_threadpool(load_planning_result, store, identity, parameter_hash=state.solution_hash, planner=planner_kind)
            if not report["valid"]:
                return {"status": "OK", "kind": "json", "data": report}
            result = report.pop("result")
            report.update(stage=f"{planner_kind}_solution", **solution_payload(result))
            return {"status": "OK", "kind": "json", "data": report}


    if planner_kind == "mesh":
        @router.post("/solution/optimize-parents")
        async def optimize_parents(request: Request, body: PathEvaluationBody,
                                   authorized=Depends(authorized_project)):
            from .path_evaluation import optimize_parents as preview
            store, identity, _ = authorized
            runtime = request.app.state.runtime
            async with runtime.project_lock:
                issue = await execution_prerequisite(runtime, store, identity,
                    planner_kind="mesh", stage="get_solution")
                if issue:
                    return operation_failure(issue, stage="mesh_parent_optimization")
                try:
                    data = await run_in_threadpool(preview, runtime, store, identity, **body.model_dump())
                except ProjectValidationError as exc:
                    data = exc.to_dict()
                except FileNotFoundError:
                    return operation_failure(("parent_optimization_failed", "Metric resource not found."),
                                             stage="mesh_parent_optimization")
                except (ValueError, KeyError, TypeError) as exc:
                    return operation_failure(("parent_optimization_failed", str(exc)),
                                             stage="mesh_parent_optimization")
                return {"status": "OK", "kind": "json", "data": data}

    async def failure_study(request, body, authorized, operation):
        from .failure_simulations import run_study
        store, identity, _ = authorized
        runtime = request.app.state.runtime
        stage = f"{planner_kind}_{operation}"
        async with runtime.project_lock:
            issue = await execution_prerequisite(runtime, store, identity,
                planner_kind=planner_kind, stage="get_solution")
            if issue:
                return operation_failure(issue, stage=stage)
            try:
                data = await run_in_threadpool(run_study, runtime, store, identity,
                    planner_kind=planner_kind, **body.model_dump())
            except ProjectValidationError as exc:
                data = exc.to_dict()
            except FileNotFoundError:
                return operation_failure(("failure_study_failed", "Metric resource not found."), stage=stage)
            except (ValueError, KeyError, TypeError) as exc:
                return operation_failure(("failure_study_failed", str(exc)), stage=stage)
            return {"status": "OK", "kind": "json", "data": data}

    @router.post("/solution/load-failure-scenarios")
    async def load_failure_scenarios(request: Request, body: FailureFileBody, authorized=Depends(authorized_project)):
        return await failure_study(request, body, authorized, "load_failure_scenarios")

    @router.post("/solution/build-failure-scenarios")
    async def build_failure_scenarios(request: Request, body: ScenarioGenerationBody,
                                      authorized=Depends(authorized_project)):
        return await failure_study(request, body, authorized, "build_failure_scenarios")

    @router.post("/solution/simulate-failures")
    async def simulate_failures(request: Request, body: SimulationBody, authorized=Depends(authorized_project)):
        return await failure_study(request, body, authorized, "simulate_failures")

    @router.post("/solution/paths-with-failures")
    async def failure_paths(request: Request, body: FailurePathsBody, authorized=Depends(authorized_project)):
        from .failure_paths import paths_with_failures
        store, identity, _ = authorized
        runtime = request.app.state.runtime
        stage = f"{planner_kind}_paths_with_failures"
        async with runtime.project_lock:
            issue = await execution_prerequisite(runtime, store, identity,
                planner_kind=planner_kind, stage="get_solution")
            if issue:
                return operation_failure(issue, stage=stage)
            try:
                data = await run_in_threadpool(paths_with_failures, runtime, store, identity,
                    planner_kind=planner_kind, **body.model_dump())
            except ProjectValidationError as exc:
                data = exc.to_dict()
            except FileNotFoundError:
                return operation_failure(("failure_paths_failed", "Metric resource not found."), stage=stage)
            except (ValueError, KeyError, TypeError) as exc:
                return operation_failure(("failure_paths_failed", str(exc)), stage=stage)
            return {"status": "OK", "kind": "json", "data": data}

    @router.post("/solution/evaluate-paths")
    async def evaluate_paths(request: Request, body: PathEvaluationBody,
                             x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
                             authorized=Depends(authorized_project)):
        store, identity, _ = authorized
        runtime = request.app.state.runtime
        async def action():
            issue = await execution_prerequisite(runtime, store, identity, planner_kind=planner_kind, stage="get_solution")
            if issue:
                return operation_failure(issue, stage=f"{planner_kind}_path_evaluation")
            from .path_evaluation import evaluate_paths as evaluate
            try:
                data = await run_in_threadpool(evaluate, runtime, store, identity,
                    planner_kind=planner_kind, **body.model_dump())
            except ProjectValidationError as exc:
                return {"status": "OK", "kind": "json", "data": exc.to_dict()}
            except (ValueError, KeyError, TypeError) as exc:
                return operation_failure(("path_evaluation_failed", str(exc)), stage=f"{planner_kind}_path_evaluation")
            return {"status": "OK", "kind": "json", "data": data}
        return await run_project_operation(runtime, store, identity, x_operation_id,
            {"method": "POST", "path": f"/projects/{identity['project_id']}/{planner_kind}/solution/evaluate-paths",
             "body": body.model_dump(mode="json")}, action, stage=f"{planner_kind}_path_evaluation")

    return router
