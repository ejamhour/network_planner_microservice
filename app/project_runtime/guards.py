"""Common active-project guards and structured stage failures."""
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from cisei_lib.project_io.project_operations import current_project_inputs
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.mesh_state import require_mesh_write, MeshStateConflict


async def operation_prerequisite(runtime, store, identity, *, allow_pending=False, operation_id=None):
    """Check active ownership/freshness without activating or rebuilding."""
    active = runtime.active_project
    if active is None:
        return "project_not_active", "Activate the compiled project before running planning operations."
    if active["project_id"] != identity["project_id"]:
        raise HTTPException(409, detail={"code": "active_project_exists",
            "message": "Close the active project before using another.", "active_project_id": active["project_id"]})
    if runtime.project_cleanup_pending:
        raise HTTPException(503, detail={"code": "project_cleanup_failed", "message": "Retry close before using this project."})
    try:
        await run_in_threadpool(require_mesh_write, store.root / identity["project_id"],
                                allow_pending=allow_pending, operation_id=operation_id)
    except MeshStateConflict as exc:
        return exc.code, str(exc)
    if await run_in_threadpool(current_project_inputs, store, identity) != active:
        return "active_project_outdated", "Close the project, rebuild if needed, and activate again."
    publication = await run_in_threadpool(OperationOutputs(store, identity).checkpoint, "compiled")
    if publication is not None:
        descriptors = publication["outputs"]["files"] + publication["outputs"].get("requires", [])
        compiled = next((item for item in descriptors if item["role"] == "compiled_scenario"), None)
        if compiled is not None and runtime.active_compiled_hash != compiled["sha256"]:
            return "active_compiled_outdated", "Compiled scenario changed. Close and activate the project again."
    if any(state.get("status") == "running" and state.get("run_id") != operation_id for state in runtime.mesh_progress.values()):
        return "project_busy", "Wait for background planning to finish before starting another operation."


def operation_failure(issue, *, stage="candidate_generation"):
    code, message = issue
    return {"status": "OK", "kind": "json", "data": {
        "valid": False, "stage": stage, "issues": [
            {"code": code, "severity": "error", "message": message}]}}


def planner_state_issue(runtime, project_id, planner_kind, stage, *, primary_tech=None):
    """In-memory dependency rules shared by actual operations and discovery."""
    options = runtime.candidate_options.get(project_id)
    graph = runtime.planning_planners.get(project_id)
    if stage == "candidates":
        if planner_kind == "mesh" and project_id not in runtime.mesh_planners:
            return "mesh_repeaters_required", "Run mesh repeater preparation before building Mesh candidates."
        if planner_kind == "mesh" and runtime.mesh_planners[project_id].expansion_status == "paused":
            return "mesh_expansion_paused", "Continue the paused Mesh batch before generating final candidates."
        return None
    if stage in {"prepare", "export"}:
        return None
    if stage == "tune":
        cell = runtime.cell_planners.get(project_id)
        if options is None or options.planner != "cell" or cell is None or primary_tech is not None and cell.primary_tech != primary_tech:
            return "cell_candidates_required", "Generate Cell candidates using the requested primary technology first."
        return None
    if graph is None or options is None:
        return "candidate_graph_missing", "Generate candidates with the requested planner first."
    if options.planner != planner_kind:
        return "candidate_planner_mismatch", "Current candidates belong to another planner. Generate candidates with the requested planner first."
    if planner_kind == "cell":
        cell = runtime.cell_planners.get(project_id)
        if cell is None or cell.graph is not graph:
            return "cell_candidates_required", "Generate Cell candidates before running Cell execution stages."
    if planner_kind == "mesh":
        mesh = runtime.mesh_planners.get(project_id)
        if mesh is None or not mesh.candidates_built or mesh.graph is not graph:
            return "mesh_candidates_required", "Build Mesh candidates from the prepared expansion before running Mesh execution stages."
    state = runtime.planning_runs.get(project_id)
    if stage == "get_metrics" and (state is None or not state.metric_requests):
        return "metrics_missing", "Compute metrics with the requested planner first."
    if stage == "solve" and (state is None or not state.metrics_ready or any(edge not in graph.edge_metrics for edge in graph.candidate_edges)):
        return "metrics_incomplete", "Compute all candidate metrics before solving."
    if stage in {"get_solution", "prune"} and (state is None or state.solution_hash is None):
        return "solution_missing", "Solve the current planner metrics first."


async def execution_prerequisite(runtime, store, identity, *, planner_kind, stage="compute", primary_tech=None):
    issue = await operation_prerequisite(runtime, store, identity,
        allow_pending=stage in {"inspect", "get_metrics", "get_solution"})
    return issue or planner_state_issue(runtime, identity["project_id"], planner_kind, stage, primary_tech=primary_tech)
