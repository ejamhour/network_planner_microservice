"""Hub-level project identities survive worker timeout and replacement."""
import os
import sqlite3
from tempfile import TemporaryFile
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse

from cisei_lib.project_io.project_store import ProjectAccessDenied, ProjectNotFound, ProjectStore
from cisei_lib.project_io.project_sync import SyncInputError, sync_archive
from cisei_lib.project_io.project_operations import project_report
from cisei_lib.project_io.operation_outputs import OperationOutputs, OutputUnavailable
from cisei_lib.project_io.operation_execution import OperationExecution, OperationConflict
from cisei_lib.project_io.project_build import build_project_operation
from cisei_lib.project_io.restore_archive import RestoreInputError
from cisei_lib.project_io.mesh_state import MeshStateConflict

router = APIRouter(prefix="/projects", tags=["projects"])


class CreateProjectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_path: str


def get_project_store():
    return ProjectStore(os.environ.get("PLANNING_PROJECT_ROOT", "temp"))


@router.post("", status_code=201)
def create_project(body: CreateProjectBody, store=Depends(get_project_store)):
    try:
        data = store.create(body.project_path)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "invalid_project_path", "message": str(exc)}) from exc
    except OSError as exc:
        raise HTTPException(500, detail={"code": "project_storage_error", "message": "Could not create project storage"}) from exc
    return {"status": "OK", "kind": "json", "data": data}


def authorized_project(project_id: str, x_project_token: str = Header(...), store=Depends(get_project_store)):
    try:
        data = store.resume(project_id, x_project_token)
    except ProjectNotFound as exc:
        raise HTTPException(404, detail={"code": "project_not_found", "message": str(exc)}) from exc
    except ProjectAccessDenied as exc:
        raise HTTPException(403, detail={"code": "project_access_denied", "message": str(exc)}) from exc
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(500, detail={"code": "project_storage_error", "message": "Could not recover project storage"}) from exc
    return store, data, x_project_token


def authorized_close(project_id: str, x_project_token: str = Header(...), store=Depends(get_project_store)):
    try:
        closed = store.closed(project_id, x_project_token)
    except ProjectAccessDenied as exc:
        raise HTTPException(403, detail={"code": "project_access_denied", "message": str(exc)}) from exc
    except ProjectNotFound as exc:
        raise HTTPException(404, detail={"code": "project_not_found", "message": str(exc)}) from exc
    if closed is not None:
        return store, closed, True
    store, identity, _ = authorized_project(project_id, x_project_token, store)
    return store, identity, False


@router.get("/{project_id}/close-requirements")
def project_close_requirements(authorized=Depends(authorized_close)):
    from cisei_lib.project_io.project_close import close_requirements, CloseBlocked
    store, identity, closed = authorized
    if closed:
        return {"status": "OK", "kind": "json", "data": {"project_id": identity["project_id"], "closing": True}}
    try:
        data = close_requirements(store, identity)
    except CloseBlocked as exc:
        raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
    return {"status": "OK", "kind": "json", "data": data}


@router.post("/{project_id}/resume")
def resume_project(authorized=Depends(authorized_project)):
    _, data, _ = authorized
    return {"status": "OK", "kind": "json", "data": data}


@router.get("/{project_id}/status")
async def project_status(request: Request, authorized=Depends(authorized_project)):
    from app.project_runtime.project_status import storage_status, worker_status
    store, identity, _ = authorized
    try:
        runtime = getattr(request.app.state, "runtime", None)
        data = (await worker_status(runtime, store, identity) if runtime is not None
                else await run_in_threadpool(storage_status, store, identity))
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        raise HTTPException(500, detail={"code": "project_status_error", "message": "Could not inspect saved project state"}) from exc
    return {"status": "OK", "kind": "json", "data": data}


@router.get("/{project_id}/operations/{operation_id}")
def recover_project_operation(operation_id: str, authorized=Depends(authorized_project)):
    store, identity, _ = authorized
    try:
        saved = OperationExecution(OperationOutputs(store, identity)).status(operation_id)
    except (KeyError, ValueError) as exc:
        raise HTTPException(404, detail={"code": "operation_not_found", "message": "Operation not found"}) from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(500, detail={"code": "project_storage_error", "message": "Could not recover operation outputs"}) from exc
    return saved


@router.get("/{project_id}/operations/{operation_id}/files/{path:path}")
def download_project_output(operation_id: str, path: str, authorized=Depends(authorized_project)):
    store, identity, _ = authorized
    try:
        source, descriptor = OperationOutputs(store, identity).download(operation_id, path)
    except OutputUnavailable as exc:
        raise HTTPException(410, detail={"code": "output_version_unavailable", "message": "Output version is unavailable"}) from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(404, detail={"code": "operation_file_not_found", "message": "Operation file not found"}) from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(500, detail={"code": "project_storage_error", "message": "Could not read operation outputs"}) from exc
    return FileResponse(source, media_type=descriptor["media_type"])


@router.post("/{project_id}/sync")
async def sync_project(request: Request, authorized=Depends(authorized_project)):
    store, identity, token = authorized
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/zip":
        raise HTTPException(415, detail={"code": "invalid_upload_type", "message": "Expected an application/zip upload"})
    try:
        with TemporaryFile(mode="w+b") as upload:
            async for chunk in request.stream():
                await run_in_threadpool(upload.write, chunk)
            upload.seek(0)
            data = await run_in_threadpool(sync_archive, store, identity["project_id"], token, upload)
    except MeshStateConflict as exc:
        raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
    except SyncInputError as exc:
        raise HTTPException(422, detail={"code": "invalid_sync", "message": str(exc)}) from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(500, detail={"code": "project_storage_error", "message": "Could not synchronize project inputs"}) from exc
    return {"status": "OK", "kind": "json", "data": data}


@router.post("/{project_id}/validate")
def validate_project_inputs(authorized=Depends(authorized_project)):
    store, identity, _ = authorized
    try:
        data = project_report(store, identity)
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(500, detail={"code": "project_storage_error", "message": "Could not validate project inputs"}) from exc
    return {"status": "OK", "kind": "json", "data": data}


@router.post("/{project_id}/restore")
async def restore_project_outputs(request: Request,
    x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
    authorized=Depends(authorized_project)):
    from app.project_runtime.project_restore import restore_project_archive
    store, identity, _ = authorized
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/zip":
        raise HTTPException(415, detail={"code": "invalid_restore_type", "message": "Expected an application/zip restoration archive"})
    try:
        with TemporaryFile(mode="w+b") as upload:
            async for chunk in request.stream():
                await run_in_threadpool(upload.write, chunk)
            upload.seek(0)
            return await run_in_threadpool(restore_project_archive, store, identity, x_operation_id or uuid4().hex, upload)
    except MeshStateConflict as exc:
        raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
    except OperationConflict as exc:
        raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
    except RestoreInputError as exc:
        raise HTTPException(422, detail={"code": exc.code, "message": str(exc), "file": exc.file}) from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(500, detail={"code": "project_storage_error", "message": "Could not publish restored project artifacts"}) from exc


@router.post("/{project_id}/build")
def build_project_scenario(
    x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
    authorized=Depends(authorized_project),
):
    store, identity, _ = authorized
    try:
        response = build_project_operation(store, identity, x_operation_id or uuid4().hex)
    except MeshStateConflict as exc:
        raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
    except OperationConflict as exc:
        raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(500, detail={"code": "project_storage_error", "message": "Could not compile project inputs"}) from exc
    return response


@router.get("/{project_id}/mesh/proposal")
def get_project_proposal(authorized=Depends(authorized_project)):
    from app.project_runtime.mesh_operations import load_proposal
    store, identity, _ = authorized
    state, artifacts = load_proposal(store, identity)
    publication = OperationOutputs(store, identity).checkpoint_manifest("mesh_proposal")
    return {"status": "OK", "kind": "json", "data": {**state, "artifacts": artifacts,
        "publication_operation_id": publication["outputs"]["operation_id"] if publication else None}}


@router.post("/{project_id}/mesh/proposals/{proposal_id}/discard")
def discard_project_proposal(proposal_id: str,
    x_operation_id: str | None = Header(default=None, pattern=r"^[0-9a-f]{32}$"),
    authorized=Depends(authorized_project)):
    from cisei_lib.project_io.project_operations import _locked_inputs
    from cisei_lib.project_io.mesh_state import require_mesh_write, PROPOSAL_POINTER
    from cisei_lib.project_io.output_files import write_json_output
    from app.project_runtime.mesh_operations import load_proposal
    store, identity, _ = authorized
    outputs = OperationOutputs(store, identity)
    execution = OperationExecution(outputs)
    operation_id = x_operation_id or uuid4().hex
    key = {"method": "POST", "path": f"/projects/{identity['project_id']}/mesh/proposals/{proposal_id}/discard"}
    try:
        previous = execution.begin(operation_id, key)
        if previous is not None:
            return previous
        with _locked_inputs(store, identity) as (_, _, inputs):
            require_mesh_write(store.root / identity["project_id"], allow_pending=True)
            pointer, artifacts = load_proposal(store, identity)
            if pointer["state"] != "awaiting_decision" or pointer["proposal_id"] != proposal_id:
                raise MeshStateConflict("proposal_not_pending", "This is not the pending proposal.")
            pointer = {**pointer, "state": "discarded", "decision_operation_id": operation_id}
            write_json_output(outputs.destination(PROPOSAL_POINTER), pointer)
            report = {"valid": True, "stage": "mesh_discard", "issues": [], **inputs,
                      "proposal_id": proposal_id, "proposal_state": "discarded"}
            return outputs.publish(operation_id, key, report,
                [(PROPOSAL_POINTER, "mesh_proposal_state", "application/json")],
                input_revision=inputs["input_revision"], input_hash=inputs["input_hash"],
                requires=[item for item in artifacts if item["role"] == "mesh_proposal"],
                checkpoint_keys=("mesh_proposal",), checkpoint_state={"proposal": pointer})
    except OperationConflict as exc:
        raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
    except Exception as exc:
        execution.fail(operation_id, {"valid": False, "stage": "mesh_discard", "issues": [{
            "code": "proposal_discard_failed", "severity": "error", "message": "The discard was not committed."}]})
        if isinstance(exc, MeshStateConflict):
            raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
        raise HTTPException(500, detail={"code": "proposal_discard_failed", "message": "Could not persist proposal discard."}) from exc
