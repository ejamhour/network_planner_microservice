"""Cell-specific tuning; policy and applied orientations live in effective profiles."""
from typing import Literal
from fastapi import APIRouter, Depends, Request, Header
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.routes_projects import authorized_project
from app.planning_support import CandidateTuneBody, _table_records, _evaluation_payload
from .guards import execution_prerequisite, operation_failure
from .execution_routes import execution_router
from cisei_lib.project_io.compiled_scenario import APPLIED_PLACEMENTS
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.output_files import write_json_output
from cisei_lib.project_io.project_operations import _locked_inputs
from .operation_delivery import run_project_operation, publish_project_operation
from .cell_placements import commit_cell_placements

router = APIRouter(prefix="/projects/{project_id}/cell", tags=["project cell"])


class CellEvaluationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rank_threshold: float = Field(ge=0, allow_inf_nan=False)


@router.post("/evaluation")
async def evaluate(request: Request, body: CellEvaluationBody,
                   x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
                   authorized=Depends(authorized_project)):
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    project_id = identity["project_id"]
    stage = "cell_evaluation"
    path = "evaluation.json"

    async def action():
        issue = await execution_prerequisite(runtime, store, identity, planner_kind="cell", stage="get_solution")
        if issue:
            return operation_failure(issue, stage=stage)
        cell = runtime.cell_planners[project_id]
        report = await run_in_threadpool(_evaluation_payload, cell.graph, rank_threshold=body.rank_threshold,
                                         primary_tech=cell.primary_tech, solution_kind="cell")
        return {"data": {"valid": True, **report}}

    def commit(operation_id, request_key, report):
        with _locked_inputs(store, identity) as locked:
            _, _, inputs = locked
            artifacts = ()
            if report["valid"] and inputs != runtime.active_project:
                report = operation_failure(("active_project_outdated", "Inputs changed before evaluation was saved."),
                                           stage=stage)["data"]
            if report["valid"]:
                metadata = {"valid": True, "stage": stage, "issues": [], **inputs, "file": path,
                            "solution_hash": runtime.planning_runs[project_id].solution_hash}
                write_json_output(OperationOutputs(store, identity).destination(path), {**metadata, **report})
                report = {**metadata, "quality_summary": report["quality_summary"]}
                artifacts = ((path, "evaluation", "application/json"),)
            return publish_project_operation(runtime, store, identity, operation_id, request_key, report,
                capture_planning=False, artifact_files=artifacts, locked_inputs=locked)

    return await run_project_operation(runtime, store, identity, x_operation_id,
        {"method": "POST", "path": f"/projects/{project_id}/cell/evaluation", "body": body.model_dump(mode="json")},
        action, stage=stage, commit=commit)


@router.get("/link")
async def inspect_link(request: Request, src: str, dst: str, authorized=Depends(authorized_project)):
    """Resolve one active Cell candidate for the Features service."""
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    async with runtime.project_lock:
        issue = await execution_prerequisite(runtime, store, identity, planner_kind="cell", stage="inspect")
        if issue:
            return operation_failure(issue, stage="cell_link_inspection")
        graph = runtime.planning_planners[identity["project_id"]]
        attrs = graph._edge_attrs(src, dst)
        if not attrs or attrs.get("kind") == "internal":
            return operation_failure(("radio_link_required", "Select a radio link from the current candidates."),
                                     stage="cell_link_inspection")
        nodes = {node.node_id: node for node in graph.rpl_nodes}
        if src not in nodes or dst not in nodes or not graph._compatible(nodes[src], nodes[dst]):
            return operation_failure(("incompatible_radio_link", "Select two compatible radio interfaces."),
                                     stage="cell_link_inspection")
        tx, rx = nodes[src].extra, nodes[dst].extra
        link = {
            "tx": graph.nodes[tx["site_id"]].site.geo_pos,
            "rx": graph.nodes[rx["site_id"]].site.geo_pos,
            "tx_ha": tx["mount_height_m"], "rx_ha": rx["mount_height_m"],
            "freq_mhz": tx["freq_mhz"],
        }
        if link["tx_ha"] is None or link["rx_ha"] is None:
            return operation_failure(("mount_height_required", "Set the mount height at both ends of the link."),
                                     stage="cell_link_inspection")
        if link["tx"] == link["rx"] or not link["freq_mhz"]:
            return operation_failure(("invalid_radio_geometry", "Select a link with distinct endpoints and a valid frequency."),
                                     stage="cell_link_inspection")
        return {"status": "OK", "kind": "json", "data": {"valid": True, "link": link}}


class CellTuneBody(CandidateTuneBody):
    model_config = ConfigDict(extra="forbid")
    planner: Literal["cell"] = "cell"
    apply_rotation: bool = True


@router.post("/sectors/tune")
async def tune_sectors(request: Request, body: CellTuneBody,
                       x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
                       authorized=Depends(authorized_project)):
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    rotations = {}
    async def action():
        issue = await execution_prerequisite(runtime, store, identity, planner_kind="cell", stage="tune", primary_tech=body.primary_tech)
        if issue:
            return operation_failure(issue, stage="cell_tuning")
        cell = runtime.cell_planners[identity["project_id"]]
        try:
            tuned = await run_in_threadpool(cell.tune_sectors,
                **body.model_dump(exclude={"planner", "preserve_existing", "primary_tech", "apply_rotation", "prune_empty"}),
                apply_rotation=False, prune_empty=False)
        except (ValueError, KeyError, TypeError):
            return operation_failure(("cell_tuning_failed", "Could not suggest sector orientations. Review the tuning settings."),
                                     stage="cell_tuning")
        rows = _table_records(tuned["rotation"])
        if body.apply_rotation:
            rotations.update(cell.proposed_azimuths(rows))
            for row in rows:
                row["applied"] = any(sector.node_id in rotations for sector in cell._cell_sector_nodes(row["cell_site_id"]))
        return {"status": "OK", "kind": "json", "data": {
            "valid": True, "stage": "cell_tuning", "issues": [], **runtime.active_project,
            "candidate_edges": tuned["candidate_edges"], "rotation": rows,
            **{key: _table_records(tuned[key]) for key in ("prune", "sectors")}}}

    def commit(operation_id, request_key, report):
        if report["valid"] and (rotations or body.prune_empty):
            return commit_cell_placements(runtime, store, identity, operation_id, request_key, report,
                rotations=rotations, candidate_options=body, prune_empty=body.prune_empty, site_ids=body.site_ids)
        return publish_project_operation(runtime, store, identity, operation_id, request_key, report)

    return await run_project_operation(runtime, store, identity, x_operation_id,
        {"method": "POST", "path": f"/projects/{identity['project_id']}/cell/sectors/tune",
         "body": body.model_dump(mode="json")}, action, stage="cell_tuning", commit=commit)


@router.post("/sectors/reset")
async def reset_sector_orientations(request: Request,
                                    x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
                                    authorized=Depends(authorized_project)):
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    project_id = identity["project_id"]
    async def action():
        issue = await execution_prerequisite(runtime, store, identity, planner_kind="cell", stage="tune")
        if issue:
            return operation_failure(issue, stage="cell_orientation_reset")
        cell = runtime.cell_planners[project_id]
        reset_sites = sorted(cell.sector_rotation_by_site)
        applied = OperationOutputs(store, identity).destination(APPLIED_PLACEMENTS)
        return {"status": "OK", "kind": "json", "data": {
            "valid": True, "stage": "cell_orientation_reset", "issues": [], **runtime.active_project,
            "reset_sites": reset_sites, "removed": applied.is_file()}}

    def commit(operation_id, request_key, report):
        if report["valid"] and (report["removed"] or report["reset_sites"]):
            return commit_cell_placements(runtime, store, identity, operation_id, request_key, report,
                candidate_options=runtime.candidate_options[project_id], remove=True)
        return publish_project_operation(runtime, store, identity, operation_id, request_key, report)

    return await run_project_operation(runtime, store, identity, x_operation_id,
        {"method": "POST", "path": f"/projects/{project_id}/cell/sectors/reset"},
        action, stage="cell_orientation_reset", commit=commit)


# Cell opts into network execution as a sibling of Graph, not a Graph subclass.
router.include_router(execution_router("cell"))
