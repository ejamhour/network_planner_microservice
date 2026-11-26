"""Published Mesh decision state and storage-side mutation barriers.

Read only committed publication metadata. Mutable files left by unsuccessful
attempts must not create or clear a pending decision. The input lock serializes
these checks with publication, sync, build and decision transitions.
"""
import json
import sqlite3
from pathlib import Path

from .operation_outputs import OperationOutputs
from .operation_execution import OperationExecution

PROPOSAL_POINTER = "outputs/mesh/proposal.json"


class MeshStateConflict(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def pending_state(store, identity):
    database = store.root / identity["project_id"] / ".outputs" / "journal.sqlite"
    if not database.exists():
        return {"state": "none", "proposal_id": None}
    connection = sqlite3.connect(database)
    try:
        row = connection.execute("SELECT p.response FROM checkpoints c JOIN publications p ON p.operation_id=c.operation_id WHERE c.name='mesh_proposal'").fetchone()
        if row:
            return json.loads(row[0])["outputs"]["state"]["proposal"]
        return {"state": "none", "proposal_id": None}
    finally:
        connection.close()


def require_mesh_write(directory, *, allow_pending=False, operation_id=None):
    """Use under the input lock, including for hub-only sync/build requests."""
    from .project_store import ProjectStore
    directory = Path(directory)
    database = directory / ".outputs" / "journal.sqlite"
    if not database.exists():
        return
    identity = json.loads((directory / ".project.json").read_text(encoding="utf-8"))
    store = ProjectStore(directory.parent)
    outputs = OperationOutputs(store, identity)
    OperationExecution(outputs).reconcile_background()
    connection = sqlite3.connect(database)
    try:
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name='executions'").fetchone():
            row = connection.execute("SELECT e.operation_id FROM executions e WHERE e.state='running' AND json_extract(e.request, '$.mesh_job')=1 AND NOT EXISTS(SELECT 1 FROM publications p WHERE p.operation_id=e.operation_id) AND e.operation_id != ? LIMIT 1", (operation_id or "",)).fetchone()
            if row:
                raise MeshStateConflict("project_busy", "A Mesh operation is running. Inspect its operation ID for completion.")
        if not allow_pending and pending_state(store, identity)["state"] == "awaiting_decision":
            raise MeshStateConflict("proposal_decision_required", "Apply or discard the pending link proposal before changing the project.")
    finally:
        connection.close()
