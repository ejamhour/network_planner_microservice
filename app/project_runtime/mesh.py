"""Mesh-specific project adapters; source interpretation stays server-side."""
import asyncio
from copy import copy
from dataclasses import replace
import sqlite3
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter, Depends, Request, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from app.routes_projects import authorized_project
from app.planning_support import MeshNetworkBody, prepare_mesh_repeaters
from cisei_lib.planners.mesh.options import MeshNetworkOptions
from cisei_lib.project_io.mesh_inputs import prepare_mesh_inputs
from cisei_lib.project_io.diagnostics import ProjectValidationError
from cisei_lib.project_io.operation_execution import OperationExecution, OperationConflict, job_lease
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.project_operations import _locked_inputs
from cisei_lib.project_io.mesh_state import MeshStateConflict, PROPOSAL_POINTER, require_mesh_write
from cisei_lib.project_io.output_files import write_json_output
from .guards import operation_prerequisite, execution_prerequisite, operation_failure
from .operation_delivery import run_project_operation, publish_project_operation
from .execution_routes import execution_router, NetworkSolveBody
from .execution import solve_execution
from . import mesh_operations

router = APIRouter(prefix="/projects", tags=["project mesh"])
router.include_router(execution_router("mesh"), prefix="/{project_id}/mesh")


class ProjectMeshRepeaterBody(MeshNetworkOptions):
    """Only execution controls; pole inventory always comes from server files."""
    model_config = ConfigDict(extra="forbid")
    geo_base_url: str | None = None


@router.post("/{project_id}/mesh/add_repeaters")
async def add_project_repeaters(request: Request, body: ProjectMeshRepeaterBody,
                                x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
                                authorized=Depends(authorized_project)):
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    async def action():
        issue = await operation_prerequisite(runtime, store, identity)
        if issue:
            return operation_failure(issue, stage="mesh_preparation")
        try:
            controls = body.model_dump(exclude_unset=True, exclude={"geo_base_url"})
            inputs = await run_in_threadpool(prepare_mesh_inputs, store, identity,
                runtime.planning_scenarios[identity["project_id"]], runtime.active_project, controls)
            prepared = MeshNetworkBody(**inputs, geo_base_url=body.geo_base_url)
            result = await prepare_mesh_repeaters(runtime, identity["project_id"], prepared)
        except ProjectValidationError as exc:
            report = exc.to_dict()
            report["stage"] = "mesh_preparation"
            return {"status": "OK", "kind": "json", "data": report}
        except ValueError as exc:
            return operation_failure(("mesh_preparation_failed", str(exc)), stage="mesh_preparation")
        return {"status": "OK", "kind": "json", "data": {
            "valid": True, "stage": "mesh_preparation", "issues": [],
            **runtime.active_project, "result": result}}
    return await run_project_operation(runtime, store, identity, x_operation_id,
        {"method": "POST", "path": f"/projects/{identity['project_id']}/mesh/add_repeaters",
         "body": body.model_dump(mode="json")}, action, stage="mesh_preparation")


@router.post("/{project_id}/mesh/remove_unused_repeaters")
async def remove_project_repeaters(request: Request,
    x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
    authorized=Depends(authorized_project)):
    """Prune through the existing Mesh algorithm; publish final results/state.

    Stage the new engine so solver/result-save failures leave the accepted active
    graph intact. The domain operation solves its retained graph once; result
    persistence must not run that solve again. Publication uses the common layer.
    """
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    project_id = identity["project_id"]
    async def action():
        issue = await execution_prerequisite(runtime, store, identity, planner_kind="mesh", stage="prune")
        if issue:
            return operation_failure(issue, stage="mesh_pruning")
        engine = runtime.mesh_planners[project_id]
        graph, state = engine.graph, runtime.planning_runs[project_id]
        options = NetworkSolveBody(max_edge_metric=graph.last_max_edge_metric,
                                   parent_set_size=graph.last_parent_set_size)
        staged = copy(engine)
        try:
            if not staged.pruned:
                await run_in_threadpool(staged.remove_unused_repeaters)
            runtime.mesh_planners[project_id] = staged
            runtime.planning_planners[project_id] = staged.graph
            runtime.planning_runs[project_id] = replace(state)
            data = await run_in_threadpool(solve_execution, runtime, store, identity, options,
                                          planner_kind="mesh", already_solved=True)
        except Exception as exc:
            runtime.mesh_planners[project_id] = engine
            runtime.planning_planners[project_id] = graph
            runtime.planning_runs[project_id] = state
            if isinstance(exc, ProjectValidationError):
                return {"status": "OK", "kind": "json", "data": exc.to_dict()}
            if isinstance(exc, (ValueError, KeyError, TypeError, RuntimeError)):
                return operation_failure(("mesh_pruning_failed", str(exc)), stage="mesh_pruning")
            if isinstance(exc, (OSError, sqlite3.Error)):
                raise HTTPException(500, detail={"code": "project_storage_error",
                    "message": "Could not persist the pruned result. Previous active state was preserved."}) from exc
            raise
        return {"status": "OK", "kind": "json", "data": {
            "valid": True, "stage": "mesh_pruning", "issues": [], **runtime.active_project, **data}}
    return await run_project_operation(runtime, store, identity, x_operation_id,
        {"method": "POST", "path": f"/projects/{project_id}/mesh/remove_unused_repeaters"},
        action, stage="mesh_pruning")


class MeshJobBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    options: dict = Field(default_factory=dict)
    geo_base_url: str | None = None
    geo_timeout: float = Field(default=120.0, gt=0, allow_inf_nan=False)

    @field_validator("options")
    @classmethod
    def valid_options(cls, value):
        if set(value) - MeshNetworkOptions.model_fields.keys():
            raise ValueError("Unknown Mesh search option")
        return MeshNetworkOptions.model_validate(value, context={"partial": True}).model_dump(exclude_unset=True)


class MeshBatchBody(MeshJobBody):
    max_rounds: int | None = Field(default=1, ge=1, strict=True)
    retry_configs: list[dict] | None = None

    @field_validator("retry_configs")
    @classmethod
    def valid_retries(cls, value):
        if any("preserve_planned_links" in item for item in value or []):
            raise ValueError("Retry profiles cannot change preservation mode")
        return None if value is None else [cls.valid_options(item) for item in value]


class MeshProposalBody(MeshJobBody):
    node_id: str = Field(min_length=1)
    parent_id: str = Field(min_length=1)

    @field_validator("options")
    @classmethod
    def proposal_options(cls, value):
        if set(value) & {"parent_candidates", "final_degree", "preserve_planned_links"}:
            raise ValueError("Parent selection and final degree do not apply to an explicitly selected link")
        return value


async def start_mesh_job(request, authorized, body, operation_id, *, proposal=False):
    """Acknowledge before RF work; hold the OS lease through publication."""
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    if runtime.project_lock.locked():
        raise HTTPException(409, detail={"code": "project_busy", "message": "A planning operation is running."})
    operation_id = operation_id or uuid4().hex
    suffix = "proposals" if proposal else "expansions"
    key = {"method": "POST", "path": f"/projects/{identity['project_id']}/mesh/{suffix}",
           "body": body.model_dump(mode="json"), "mesh_job": True}
    outputs = OperationOutputs(store, identity)
    execution = OperationExecution(outputs)
    lease = job_lease(outputs, operation_id)
    started = False
    try:
        lease.__enter__()
    except (BlockingIOError, PermissionError) as exc:
        raise HTTPException(409, detail={"code": "operation_in_progress", "message": "Recover the running operation."}) from exc
    try:
        async with runtime.project_lock:
            previous = await run_in_threadpool(execution.begin, operation_id, key)
            if previous is not None:
                return previous
            issue = await operation_prerequisite(runtime, store, identity, operation_id=operation_id)
            if issue:
                await run_in_threadpool(execution.fail, operation_id, operation_failure(issue, stage="mesh_operation")["data"])
                raise HTTPException(409, detail={"code": issue[0], "message": issue[1]})
            project_id = identity["project_id"]
            old = {name: getattr(runtime, name).get(project_id) for name in
                   ("mesh_planners", "planning_planners", "planning_runs", "candidate_options")}
            state = {"status": "running", "stage": "queued", "run_id": operation_id}
            runtime.mesh_progress[project_id] = state
            files, metadata = [], {}
            last = [0.0]
            def progress(values):
                state.update(values, status="running")
                if monotonic() - last[0] >= 0.2:
                    public = {k: v for k, v in state.items() if k not in {"task"}}
                    execution.progress(operation_id, public)
                    last[0] = monotonic()
            async def action():
                issue = await operation_prerequisite(runtime, store, identity, operation_id=operation_id)
                if issue:
                    return operation_failure(issue, stage="mesh_operation")
                try:
                    if proposal:
                        report, pointer, artifacts = await mesh_operations.create_proposal(runtime, store, identity, body, operation_id)
                        files.extend(artifacts)
                        metadata["proposal"] = pointer
                    else:
                        report = await mesh_operations.run_batch(runtime, store, identity, body, progress)
                except MeshStateConflict as exc:
                    return operation_failure((exc.code, str(exc)), stage="mesh_proposal" if proposal else "mesh_batch")
                except ProjectValidationError as exc:
                    return {"status": "OK", "kind": "json", "data": exc.to_dict()}
                except ValueError as exc:
                    return operation_failure(("mesh_search_failed", str(exc)), stage="mesh_proposal" if proposal else "mesh_batch")
                return {"status": "OK", "kind": "json", "data": report}
            async def run():
                try:
                    response = await run_project_operation(runtime, store, identity, operation_id, key, action,
                        stage="mesh_proposal" if proposal else "mesh_batch", reserved=True,
                        artifact_files=files, extra_checkpoint_keys=("mesh_proposal",) if proposal else (),
                        extra_state=metadata)
                    state.update(status="complete", stage="complete")
                    if not response["data"].get("valid"):
                        for name, value in old.items():
                            if value is None:
                                getattr(runtime, name).pop(project_id, None)
                            else:
                                getattr(runtime, name)[project_id] = value
                except BaseException as exc:
                    for name, value in old.items():
                        if value is None:
                            getattr(runtime, name).pop(project_id, None)
                        else:
                            getattr(runtime, name)[project_id] = value
                    state.update(status="failed", stage="interrupted" if isinstance(exc, asyncio.CancelledError) else "failed")
                    await run_in_threadpool(execution.fail, operation_id, operation_failure(
                        ("operation_interrupted" if isinstance(exc, asyncio.CancelledError) else "mesh_job_failed",
                         "The operation did not complete. Continue explicitly from the last saved state."), stage="mesh_operation")["data"])
                finally:
                    lease.__exit__(None, None, None)
            state["task"] = asyncio.create_task(run())
            started = True
        return {"status": "OK", "kind": "json", "data": {"operation_id": operation_id,
                "state": "running", "status_path": f"/projects/{project_id}/operations/{operation_id}"}}
    except OperationConflict as exc:
        raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
    finally:
        if not started:
            lease.__exit__(None, None, None)


@router.post("/{project_id}/mesh/expansions", status_code=202)
async def start_project_expansion(request: Request, body: MeshBatchBody,
    x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
    authorized=Depends(authorized_project)):
    return await start_mesh_job(request, authorized, body, x_operation_id)


@router.post("/{project_id}/mesh/proposals", status_code=202)
async def start_project_proposal(request: Request, body: MeshProposalBody,
    x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
    authorized=Depends(authorized_project)):
    return await start_mesh_job(request, authorized, body, x_operation_id, proposal=True)


@router.get("/{project_id}/mesh/search-options")
async def project_search_options(request: Request, authorized=Depends(authorized_project)):
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    from cisei_lib.project_io.compiled_scenario import read_compiled_scenario
    def read():
        with _locked_inputs(store, identity) as (folder, _, _):
            config = read_compiled_scenario(folder / "compiled_scenario.json")
            mesh = dict(config.get("mesh", {}))
            network = mesh.pop("network", {})
            controls = {k: v for k, v in {**mesh, **network}.items() if k in MeshNetworkOptions.model_fields}
            return MeshNetworkOptions.model_validate(controls).model_dump()
    defaults = await run_in_threadpool(read)
    mesh = runtime.mesh_planners.get(identity["project_id"])
    return {"status": "OK", "kind": "json", "data": {"fields": MeshNetworkOptions.model_json_schema()["properties"],
        "defaults": defaults, "effective": {k: v for k, v in mesh.request_options.items() if k != "poles"} if mesh else defaults,
        "batch": getattr(mesh, "batch_state", None)}}


@router.get("/{project_id}/mesh/path-options")
async def project_path_options(request: Request, node_id: str | None = None, authorized=Depends(authorized_project)):
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    async with runtime.project_lock:
        issue = await operation_prerequisite(runtime, store, identity, allow_pending=True)
        if issue:
            return operation_failure(issue, stage="mesh_path_options")
        current = runtime.mesh_planners.get(identity["project_id"])
        if current is None:
            return operation_failure(("mesh_expansion_required", "Run a Mesh batch first."), stage="mesh_path_options")
        engine = await run_in_threadpool(mesh_operations.new_engine, runtime, store, identity,
            {k: v for k, v in current.request_options.items() if k != "poles"}, None, search=False)
        data = engine.path_study_inputs(mesh_operations.latest_baseline(current), node_id)
        if node_id is not None:
            _, served, parents = data
            data = [{"node_id": n.node_id, "rank": served[n.node_id]["rank"]} for n in parents]
            data.sort(key=lambda row: (row['rank'], row['node_id']))
        return {"status": "OK", "kind": "json", "data": data}


@router.get("/{project_id}/mesh/link")
async def inspect_mesh_link(request: Request, src: str, dst: str, authorized=Depends(authorized_project)):
    """Resolve inspection geometry without searching, proposing or changing the network."""
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    async with runtime.project_lock:
        issue = await operation_prerequisite(runtime, store, identity, allow_pending=True)
        if issue:
            return operation_failure(issue, stage="mesh_link_inspection")
        current = runtime.mesh_planners.get(identity["project_id"])
        if current is None:
            return operation_failure(("mesh_expansion_required", "Run a Mesh batch first."), stage="mesh_link_inspection")
        engine = await run_in_threadpool(mesh_operations.new_engine, runtime, store, identity,
            {k: v for k, v in current.request_options.items() if k != "poles"}, None, search=False)
        try:
            source, _, parents = engine.path_study_inputs(mesh_operations.latest_baseline(current), src)
            parent = next((n for n in parents if n.node_id == dst), None)
            if parent is None:
                raise ValueError('Select an eligible upstream interface.')
            tx, rx = source.extra, parent.extra
            link = dict(tx=engine.graph.nodes[tx['site_id']].site.geo_pos,
                        rx=engine.graph.nodes[rx['site_id']].site.geo_pos,
                        tx_ha=tx['mount_height_m'], rx_ha=rx['mount_height_m'], freq_mhz=tx['freq_mhz'])
            if link['tx_ha'] is None or link['rx_ha'] is None or not link['freq_mhz']:
                raise ValueError('Set endpoint mount heights and a valid frequency before inspection.')
        except ValueError as exc:
            return operation_failure(("invalid_inspection_pair", str(exc)), stage="mesh_link_inspection")
        return {"status": "OK", "kind": "json", "data": {"valid": True, "link": link}}


@router.post("/{project_id}/mesh/proposals/{proposal_id}/apply")
async def apply_project_proposal(request: Request, proposal_id: str,
    x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
    authorized=Depends(authorized_project)):
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    if runtime.project_lock.locked():
        raise HTTPException(409, detail={"code": "project_busy", "message": "A planning operation is running."})
    operation_id = x_operation_id or uuid4().hex
    key = {"method": "POST", "path": f"/projects/{identity['project_id']}/mesh/proposals/{proposal_id}/apply"}
    outputs = OperationOutputs(store, identity)
    execution = OperationExecution(outputs)
    async with runtime.project_lock:
        try:
            previous = await run_in_threadpool(execution.begin, operation_id, key)
            if previous is not None:
                return previous
            issue = await operation_prerequisite(runtime, store, identity, allow_pending=True)
            if issue:
                raise MeshStateConflict(*issue)
            engine, proposal = await run_in_threadpool(mesh_operations.restore_proposal_engine, runtime, store, identity, proposal_id)
            project_id = identity["project_id"]
            old = {name: getattr(runtime, name).get(project_id) for name in
                   ("mesh_planners", "planning_planners", "candidate_options", "planning_runs")}
            def commit():
                with _locked_inputs(store, identity) as locked:
                    require_mesh_write(store.root / project_id, allow_pending=True)
                    pointer, _ = mesh_operations.load_proposal(store, identity)
                    if pointer["state"] != "awaiting_decision" or pointer["proposal_id"] != proposal_id:
                        raise MeshStateConflict("proposal_not_pending", "The proposal is no longer awaiting approval.")
                    if locked[2] != runtime.active_project:
                        raise MeshStateConflict("active_project_outdated", "Project inputs changed; activate the current project.")
                    runtime.mesh_planners[project_id] = engine
                    runtime.planning_planners[project_id] = engine.graph
                    runtime.candidate_options.pop(project_id, None)
                    runtime.planning_runs.pop(project_id, None)
                    pointer = {**pointer, "state": "applied", "decision_operation_id": operation_id}
                    write_json_output(outputs.destination(PROPOSAL_POINTER), pointer)
                    report = {"valid": True, "stage": "mesh_apply", "issues": [], **runtime.active_project,
                              "proposal_id": proposal_id, "proposal_state": "applied",
                              "result": mesh_operations.mesh_report(engine)}
                    return publish_project_operation(runtime, store, identity, operation_id, key, report,
                        artifact_files=((PROPOSAL_POINTER, "mesh_proposal_state", "application/json"),),
                        extra_checkpoint_keys=("mesh_proposal",), extra_state={"proposal": pointer}, locked_inputs=locked)
            try:
                return await run_in_threadpool(commit)
            except Exception:
                for name, value in old.items():
                    if value is None:
                        getattr(runtime, name).pop(project_id, None)
                    else:
                        getattr(runtime, name)[project_id] = value
                raise
        except OperationConflict as exc:
            raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
        except Exception as exc:
            await run_in_threadpool(execution.fail, operation_id, operation_failure(
                ("proposal_apply_failed", "Proposal application was not committed; recover the operation."), stage="mesh_apply")["data"])
            if isinstance(exc, MeshStateConflict):
                raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
            raise HTTPException(500, detail={"code": "proposal_apply_failed", "message": "Could not apply the saved proposal."}) from exc
