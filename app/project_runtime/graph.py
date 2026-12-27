"""Graph execution namespace; common stage plumbing is implemented once."""
from uuid import uuid4

import tomlkit
from starlette.concurrency import run_in_threadpool
from cisei_lib.project_io.operation_outputs import OperationOutputs
from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.planning_support import _geo_base_url
from app.routes_projects import authorized_project
from cisei_lib.planners.graph.directional import directional_proposal
from cisei_lib.project_io.placements import effective_placements
from cisei_lib.planners.graph.omni import omni_proposal
from .guards import execution_prerequisite, operation_failure
from .operation_delivery import run_project_operation, publish_project_operation
from .placement_commit import commit_placements
from .execution_routes import execution_router

router = APIRouter(prefix="/projects/{project_id}/graph")
router.include_router(execution_router("graph"))


class DirectionalBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    targets: dict[str, str] | None = None
    adjust_downtilt: StrictBool = True
    geo_base_url: str | None = None
    geo_timeout: float = Field(default=120, gt=0)


@router.post("/tune-directional-antennas")
async def tune_directional_antennas(request: Request, body: DirectionalBody,
        x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
        authorized=Depends(authorized_project)):
    return await _preview(request, authorized, x_operation_id, body, "directional")


class OmniBody(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    targets: dict[str, list[str]] | None = None
    weights: dict[str, dict[str, float]] | None = None
    shadow_width_deg: float | None = Field(default=None, gt=0, le=360)
    shadow_loss_db: float | None = Field(default=None, ge=0)


@router.post("/tune-omni-antennas")
async def tune_omni_antennas(request: Request, body: OmniBody,
        x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
        authorized=Depends(authorized_project)):
    return await _preview(request, authorized, x_operation_id, body, "omni")


async def _preview(request, authorized, x_operation_id, body, family):
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    project_id = identity["project_id"]
    stage = f"{family}_tuning"
    x_operation_id = x_operation_id or uuid4().hex

    class Terrain:
        async def point_samples(self, points, **options):
            pool = await runtime.get_geo_pool(base_url=_geo_base_url(body.geo_base_url),
                user_prefix="planning-api", pool_size=1, timeout=body.geo_timeout)
            return await pool.point_samples(points, **options)

    async def action():
        issue = await execution_prerequisite(runtime, store, identity, planner_kind="graph")
        if issue:
            return operation_failure(issue, stage=stage)
        graph = runtime.planning_planners[project_id]
        try:
            if family == "omni":
                proposal = omni_proposal(graph, **body.model_dump())
            else:
                proposal = await directional_proposal(graph, targets=body.targets,
                    adjust_downtilt=body.adjust_downtilt, geo=Terrain())
            document = effective_placements(graph.scenario)
            for iid, fields in proposal["changes"].items():
                document["placements"][iid].update(fields)
            content = tomlkit.dumps(document)
        except (ValueError, RuntimeError, OSError) as exc:
            return operation_failure((f"{family}_tuning_failed", str(exc)), stage=stage)
        return {"status": "OK", "kind": "json", "data": {
            "valid": True, "stage": stage, "issues": [], **runtime.active_project,
            "proposal_id": x_operation_id, "compiled_sha256": runtime.active_compiled_hash,
            **proposal, "content": content}}

    return await run_project_operation(runtime, store, identity, x_operation_id,
        {"method": "POST", "path": f"/projects/{project_id}/graph/tune-{family}-antennas",
         "body": body.model_dump(mode="json")}, action, stage=stage, capture_planning=False)


class ApplyPlacementBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposal_id: str = Field(pattern=r"^[0-9a-f]{32}$")


@router.post("/directional-antennas/apply")
async def apply_directional(request: Request, body: ApplyPlacementBody,
        x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
        authorized=Depends(authorized_project)):
    return await _commit(request, authorized, "directional", x_operation_id, body.proposal_id)


@router.post("/omni-antennas/apply")
async def apply_omni(request: Request, body: ApplyPlacementBody,
        x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
        authorized=Depends(authorized_project)):
    return await _commit(request, authorized, "omni", x_operation_id, body.proposal_id)


async def _commit(request, authorized, family, operation_id, proposal_id):
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    pid = identity["project_id"]
    mode = "apply"
    stage = f"{family}_{mode}"

    async def action():
        issue = await execution_prerequisite(runtime, store, identity, planner_kind="graph")
        if issue:
            return operation_failure(issue, stage=stage)
        report = {"valid": True, "stage": stage, "issues": [], **runtime.active_project}
        try:
            saved = await run_in_threadpool(OperationOutputs(store, identity).recover, proposal_id)
            preview = saved["data"]
        except KeyError:
            preview = {}
        if (preview.get("stage") != f"{family}_tuning" or not preview.get("valid")
                or preview.get("proposal_id") != proposal_id or not preview.get("changes")):
            return operation_failure((f"invalid_{family}_proposal", "Select a successful preview from this project."), stage=stage)
        if (preview["compiled_sha256"] != runtime.active_compiled_hash or
                any(preview.get(k) != v for k, v in runtime.active_project.items())):
            return operation_failure((f"stale_{family}_proposal", "The project changed. Request a new preview."), stage=stage)
        report.update(proposal_id=proposal_id, changes=preview["changes"])
        return {"status": "OK", "kind": "json", "data": report}

    def commit(op_id, key, report):
        if not report["valid"]:
            return publish_project_operation(runtime, store, identity, op_id, key, report, capture_planning=False)
        return commit_placements(runtime, store, identity, op_id, key, report,
            rotations=report.get("changes"), candidate_options=runtime.candidate_options[pid])

    key = {"method": "POST", "path": f"/projects/{pid}/graph/{family}-antennas/{mode}"}
    key["body"] = {"proposal_id": proposal_id}
    return await run_project_operation(runtime, store, identity, operation_id, key, action, stage=stage, commit=commit)
