"""Recover interrupted file installation under the project's input commit lock.

A marker lists only initially absent generated destinations. Unpublished files
are rolled back after a crash; a committed publication wins over a leftover
marker. Caller must hold the input lock, so no installer is still writing.
"""
import json
import re

from .diagnostics import ProjectIssue, ProjectReport
from .operation_execution import OperationExecution
from .operation_outputs import OperationOutputs, OutputIsInput
from .output_files import write_json_output, file_identity

MARKER = ".restore-pending.json"


def begin_install(outputs, operation_id, versions):
    path = outputs.directory / MARKER
    write_json_output(path, {"operation_id": operation_id, "files": [
        {key: item[key] for key in ("path", "size", "sha256")} for item in versions]})
    return path


def reconcile_restore(store, identity):
    marker = store.root / identity["project_id"] / MARKER
    if not marker.exists():
        return
    outputs = OperationOutputs(store, identity)
    if marker.is_symlink():
        raise ValueError("Invalid restore installation marker")
    record = json.loads(marker.read_text(encoding="utf-8"))
    operation_id = record["operation_id"]
    if not isinstance(operation_id, str) or not re.fullmatch(r"[0-9a-f]{32}", operation_id) or not isinstance(record["files"], list):
        raise ValueError("Invalid restore installation marker")
    try:
        outputs.recover(operation_id)
    except KeyError:
        connection = outputs._connection()
        try:
            published = {row[0] for row in connection.execute(
                "SELECT json_extract(file.value, '$.path') FROM publications, json_each(response, '$.outputs.files') AS file")}
        finally:
            connection.close()
        for item in record["files"]:
            try:
                target = outputs.destination(item["path"])
            except OutputIsInput:
                continue  # A later explicit sync transferred ownership to inputs.
            if item["path"] not in published and target.is_file() and file_identity(target) == (item["size"], item["sha256"]):
                target.unlink()
        OperationExecution(outputs).fail(operation_id, ProjectReport("project_restore", (
            ProjectIssue(".restore-manifest.json", "restore_interrupted",
                "Interrupted restoration was rolled back. Start a new explicit restoration operation."),)).to_dict())
    marker.unlink(missing_ok=True)
