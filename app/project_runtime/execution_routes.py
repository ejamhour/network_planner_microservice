"""Reusable stage adapters bound to an explicit planner namespace.

Graph, Cell and Mesh register sibling routers; no planner calls another planner's
API. Algorithm selection and planner result enrichment stay in execution.py.
"""
import sqlite3
from typing import Literal
from fastapi import APIRouter, Depends, Request, HTTPException, Header
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool
from app.routes_projects import authorized_project
from app.planning_support import MetricComputeBody, SolveBody, _metrics_response
from cisei_lib.project_io.diagnostics import ProjectValidationError
from cisei_lib.project_io.planning_results import load_planning_result
from .guards import execution_prerequisite, operation_failure
from .execution import compute_metrics as compute_execution_metrics, solve_execution, solution_payload, metric_progress
from .operation_delivery import run_project_operation


class MetricBody(MetricComputeBody):
    feature_group: Literal["full", "terrain_propagation"] = "full"
    feature_cache_name: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
    model_config = ConfigDict(extra="forbid")
    include_features: Literal[False] = False
    bidirectional: bool | None = None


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



def execution_router(planner_kind):
    """Register the same stage protocol for an explicitly supported planner."""
    if planner_kind not in {"graph", "cell", "mesh"}:
        raise ValueError("Unsupported network execution adapter")
    router = APIRouter(tags=[f"project {planner_kind} execution"])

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
