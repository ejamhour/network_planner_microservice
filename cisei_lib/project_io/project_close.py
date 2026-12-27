"""Explicit deletion gate: verify receipt identity, fence mutations, retain retry proof.

The caller holds the worker project lock. Input and publication transactions
serialize the final receipt check with uploads and operation reservations.
A private authenticated tombstone fences subsequent requests before removing
the project tree. It contains no project files and permits retry after reply loss.
"""
from hashlib import sha256
import json
import shutil
import sqlite3

from .operation_outputs import OperationOutputs
from .project_operations import _locked_inputs


class CloseBlocked(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def check_unfinished(connection):
    """Shared close/status guard; failed or published executions are settled."""
    if connection.execute("SELECT 1 FROM sqlite_master WHERE name='executions'").fetchone():
        if connection.execute("SELECT 1 FROM executions e WHERE state='running' AND NOT EXISTS (SELECT 1 FROM publications p WHERE p.operation_id=e.operation_id)").fetchone():
            raise CloseBlocked("project_busy", "An operation is unfinished; recover its status before closing.")


def _inventory(outputs, connection, inputs):
    check_unfinished(connection)
    files, sequence, operation_id = {}, 0, None
    for number, published_id, response in connection.execute("SELECT sequence, operation_id, response FROM publications ORDER BY sequence"):
        sequence, operation_id = number, published_id
        inventory = json.loads(response)["outputs"]
        if inventory.get("state", {}).get("applied_placements_removed") is True:
            files.pop("outputs/applied_antenna_placements.toml", None)
        for item in inventory.get("requires", []) + inventory["files"]:
            files[item["path"].casefold()] = {**{key: item[key] for key in ("path", "size", "sha256")},
                                           "operation_id": item["download_path"].split("/")[4]}
    # A later explicit sync may have removed or replaced a working layer.
    from .placement_layers import PREFIX
    from .output_files import file_identity
    for key, item in list(files.items()):
        if key.startswith(PREFIX):
            path = outputs.folder / item["path"]
            if not path.is_file() or file_identity(path)[1] != item["sha256"]:
                del files[key]
    source = sqlite3.connect(outputs.directory / ".sync.sqlite")
    try:
        sources = ([dict(path=path, size=size, sha256=digest) for path, size, digest in source.execute("SELECT path, size, sha256 FROM inputs ORDER BY path")]
                   if source.execute("SELECT 1 FROM sqlite_master WHERE name='inputs'").fetchone() else [])
    finally:
        source.close()
    # Promoted inputs now have source ownership, not generated-output ownership.
    names = {item["path"].casefold() for item in sources}
    generated = [item for item in files.values() if f"{outputs.folder.relative_to(outputs.directory / 'workspace').as_posix()}/{item['path']}".casefold() not in names]
    receipt = dict(version=1, **inputs, sequence=sequence, operation_id=operation_id, inputs=sources,
                   files=sorted(generated, key=lambda item: item["path"]))
    fingerprint = sha256(json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {**receipt, "inventory_sha256": fingerprint}


def close_requirements(store, identity):
    from .operation_execution import OperationExecution
    OperationExecution(OperationOutputs(store, identity)).reconcile_background()
    with _locked_inputs(store, identity) as (_, _, inputs):
        outputs = OperationOutputs(store, identity)
        connection = outputs._connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            return _inventory(outputs, connection, inputs)
        finally:
            connection.close()


def prepare_close(store, identity, fingerprint):
    """Commit deletion intent only for the exact inventory verified by the SDK."""
    from .operation_execution import OperationExecution
    OperationExecution(OperationOutputs(store, identity)).reconcile_background()
    with _locked_inputs(store, identity) as (_, _, inputs):
        outputs = OperationOutputs(store, identity)
        connection = outputs._connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            expected = _inventory(outputs, connection, inputs)
            if fingerprint != expected["inventory_sha256"]:
                raise CloseBlocked("close_inventory_changed", "Project files changed; verify the current close inventory again.")
            store.mark_closed(identity, fingerprint)
        finally:
            connection.close()


def delete_closed_project(store, identity):
    """Delete only this fenced UUID directory, including interrupted retries."""
    target = store.root / identity["project_id"]
    if (target.resolve() != target or target.parent != store.root
            or not store.closed_path(identity["project_id"]).is_file()):
        raise ValueError("Invalid closed project directory")
    if target.exists():
        shutil.rmtree(target)
