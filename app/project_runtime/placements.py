"""Prepare consolidation without writing or promoting source files."""
import sqlite3

import tomlkit
from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from app.routes_projects import authorized_project
from cisei_lib.project_io.placements import effective_placements
from cisei_lib.project_io.compiled_scenario import load_compiled_scenario
from cisei_lib.project_io.output_files import file_identity
from cisei_lib.project_io.placement_layers import inventory, layer_paths
from cisei_lib.project_io.project_operations import _locked_inputs
from .guards import operation_prerequisite, operation_failure

router = APIRouter(prefix="/projects", tags=["project placements"])


@router.post("/{project_id}/antenna_placements/consolidate")
async def consolidate_placements(request: Request, authorized=Depends(authorized_project)):
    store, identity, _ = authorized
    runtime = request.app.state.runtime
    issue = await operation_prerequisite(runtime, store, identity)
    if issue:
        return operation_failure(issue, stage="placement_consolidation")

    def prepare():
        with _locked_inputs(store, identity) as (folder, _, inputs):
            if inputs != runtime.active_project:
                return operation_failure(("active_project_outdated", "Reactivate the project."),
                                         stage="placement_consolidation")
            compiled = folder / "compiled_scenario.json"
            if file_identity(compiled)[1] != runtime.active_compiled_hash:
                return operation_failure(("active_compiled_outdated", "Reactivate the project."),
                                         stage="placement_consolidation")
            scenario = load_compiled_scenario(compiled)
            # The sync inventory also retains previously uploaded, unused inputs.
            # Let the client check the files it would send on the next sync.
            database = store.root / identity["project_id"] / ".sync.sqlite"
            connection = sqlite3.connect(database)
            try:
                hashes = dict(connection.execute("SELECT path, sha256 FROM inputs"))
            finally:
                connection.close()
            return {"status": "OK", "kind": "json", "data": {
                "valid": True, "stage": "placement_consolidation", "issues": [], **inputs,
                "input_files": hashes,
                "compiled_sha256": runtime.active_compiled_hash,
                "placement_layers": inventory(layer_paths(folder)),
                "content": tomlkit.dumps(effective_placements(scenario))}}

    return await run_in_threadpool(prepare)
