"""Worker-owned active project lifecycle; planning adapters live separately."""
from cisei_lib.project_io.activation_timing import collect_activation_timings, activation_stage
from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from app.routes_projects import authorized_project, authorized_close
from pydantic import BaseModel, ConfigDict, Field
from cisei_lib.project_io.project_close import prepare_close, delete_closed_project, CloseBlocked
from cisei_lib.project_io.project_operations import load_project_scenario
from cisei_lib.project_io.operation_outputs import OperationOutputs
from app.project_runtime.feature_artifacts import restore_features
from app.project_runtime.planning_checkpoints import restore_planning
from app.project_runtime.guards import operation_prerequisite

router = APIRouter(prefix="/projects", tags=["project runtime"])


@router.get("/active")
async def active_project(request: Request):
    runtime = request.app.state.runtime
    async with runtime.project_lock:
        return {"status": "OK", "kind": "json", "data": {"active_project": runtime.active_project}}


@router.post("/{project_id}/activate")
async def activate_project(request: Request, authorized=Depends(authorized_project)):
    debug = request.query_params.get('debug', '').lower() == 'true'
    with collect_activation_timings(debug) as timings:
        result = await _activate_project(request, authorized)
    if debug:
        result['data']['activation_timings'] = timings
    return result


async def _activate_project(request, authorized):
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    async with runtime.project_lock:
        active = runtime.active_project
        if active is not None and active["project_id"] != identity["project_id"]:
            raise HTTPException(409, detail={"code": "active_project_exists",
                "message": "Close the active project before activating another.",
                "active_project_id": active["project_id"]})
        if active is None and runtime.planning_scenarios:
            raise HTTPException(409, detail={"code": "active_project_exists",
                "message": "This worker contains legacy scenarios. Close/reset that session before activating a project."})
        if active is not None:
            if runtime.project_cleanup_pending:
                raise HTTPException(503, detail={"code": "project_cleanup_failed", "message": "Retry close before using this project."})
            issue = await operation_prerequisite(runtime, store, identity, allow_pending=True)
            if not issue:
                return {"status": "OK", "kind": "json", "data": {
                    "valid": True, "stage": "scenario_load", "issues": [], **active, "reused": True}}
            stale = {"active_project_outdated", "active_compiled_outdated"}
            if issue[0] in stale:
                # Reuse permits a pending proposal. Replacing the planner must not discard it.
                issue = await operation_prerequisite(runtime, store, identity)
            if issue and issue[0] not in stale:
                return {"status": "OK", "kind": "json", "data": {
                    "valid": False, "stage": "scenario_load", **active,
                    "issues": [{"code": issue[0], "severity": "error", "message": issue[1]}]}}
            if any(state.get("status") == "running" for state in runtime.mesh_progress.values()):
                raise HTTPException(409, detail={"code": "project_busy", "message": "Wait for planning to finish."})
        from cisei_lib.project_io.operation_execution import OperationExecution
        with activation_stage('Reconcile interrupted operations'):
            await run_in_threadpool(OperationExecution(OperationOutputs(store, identity)).reconcile_background)
        report, scenario = await run_in_threadpool(load_project_scenario, store, identity)
        if report["valid"]:
            try:
                cache = await run_in_threadpool(restore_features, OperationOutputs(store, identity))
            except (OSError, ValueError, KeyError, TypeError, StopIteration):
                return {"status": "OK", "kind": "json", "data": {**report, "valid": False, "reused": False,
                    "issues": [{"code": "invalid_feature_checkpoint", "severity": "error",
                                "message": "Saved feature checkpoint is incomplete or invalid; activation was not performed."}]}}
            inputs = {key: report[key] for key in ("project_id", "input_revision", "input_hash")}
            try:
                planning = await run_in_threadpool(restore_planning, inputs, OperationOutputs(store, identity), store, identity, scenario, report["compiled_sha256"])
            except (OSError, ValueError, KeyError, TypeError):
                return {"status": "OK", "kind": "json", "data": {**report, "valid": False, "reused": False,
                    "issues": [{"code": "invalid_planning_checkpoint", "severity": "error",
                                "message": "Saved planning checkpoint is incomplete or invalid; activation was not performed."}]}}
            if active is not None:
                for name in ("planning_planners", "mesh_planners", "cell_planners", "mesh_progress",
                             "feature_caches", "candidate_options", "planning_runs"):
                    getattr(runtime, name).pop(identity["project_id"], None)
            if cache is not None:
                runtime.feature_caches[identity["project_id"]] = cache
            runtime.planning_scenarios[identity["project_id"]] = scenario
            runtime.project_equipment = None
            runtime.active_project = {key: report[key] for key in ("project_id", "input_revision", "input_hash")}
            runtime.active_project_source = (store, identity)
            runtime.active_compiled_hash = report["compiled_sha256"]
            if planning is not None:
                project_id = identity["project_id"]
                runtime.planning_planners[project_id] = planning["graph"]
                if planning["options"] is not None:
                    runtime.candidate_options[project_id] = planning["options"]
                if planning["state"] is not None:
                    runtime.planning_runs[project_id] = planning["state"]
                if planning["cell"] is not None:
                    runtime.cell_planners[project_id] = planning["cell"]
                if planning["mesh"] is not None:
                    runtime.mesh_planners[project_id] = planning["mesh"]
                    runtime.mesh_progress[project_id] = {"status": "complete", "stage": "restored"}
            report["checkpoint_restored"] = planning is not None
        return {"status": "OK", "kind": "json", "data": {**report, "reused": False}}


class CloseProjectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inventory_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


@router.post("/{project_id}/close")
async def close_project(request: Request, body: CloseProjectBody, authorized=Depends(authorized_close)):
    store, identity, closed = authorized
    runtime = request.app.state.runtime
    if runtime.project_lock.locked():
        raise HTTPException(409, detail={"code": "project_busy", "message": "Wait for the current worker operation before closing."})
    async with runtime.project_lock:
        active = runtime.active_project
        if active is not None and active["project_id"] != identity["project_id"]:
            if closed:
                try:
                    await run_in_threadpool(delete_closed_project, store, identity)
                except (OSError, ValueError) as exc:
                    raise HTTPException(503, detail={"code": "project_cleanup_failed", "message": "Retry cleanup of the closed project."}) from exc
                return {"status": "OK", "kind": "json", "data": {"project_id": identity["project_id"], "closed": True, "deleted": True}}
            raise HTTPException(409, detail={"code": "active_project_exists",
                "message": "Close the active project explicitly.", "active_project_id": active["project_id"]})
        if any(state.get("status") == "running" for state in runtime.mesh_progress.values()):
            raise HTTPException(409, detail={"code": "project_busy", "message": "Wait for planning to finish before closing the project."})
        try:
            if not closed:
                # Check before resource cleanup, then recheck while fencing deletion.
                from cisei_lib.project_io.project_close import close_requirements
                inventory = await run_in_threadpool(close_requirements, store, identity)
                if inventory["inventory_sha256"] != body.inventory_sha256:
                    raise CloseBlocked("close_inventory_changed", "Verify local artifacts against the current close inventory first.")
            if active is not None:
                await runtime.close_geo_pools()
            if not closed:
                await run_in_threadpool(prepare_close, store, identity, body.inventory_sha256)
            await run_in_threadpool(delete_closed_project, store, identity)
        except CloseBlocked as exc:
            raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
        except Exception as exc:
            runtime.project_cleanup_pending = active is not None
            raise HTTPException(503, detail={"code": "project_cleanup_failed",
                "message": "Project cleanup failed. Server recovery metadata is preserved; retry close."}) from exc
        if active is not None:
            for name in ("planning_scenarios", "planning_planners", "mesh_planners", "cell_planners", "mesh_progress", "feature_caches", "candidate_options", "planning_runs"):
                getattr(runtime, name).clear()
            runtime.active_project = None
            runtime.active_project_source = None
            runtime.active_compiled_hash = None
            runtime.project_equipment = None
            runtime.project_cleanup_pending = False
        return {"status": "OK", "kind": "json", "data": {"project_id": identity["project_id"], "closed": True, "deleted": True}}
