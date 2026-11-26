"""Compile one synchronized revision and publish its exact saved artifact.

Input: authenticated storage identity and an operation ID. Output: the existing
build report plus a versioned output inventory. No upload, worker activation or
planning occurs. Expected input failures publish an empty inventory and preserve
the last compiled file; technical failures retain a failed execution record.
"""
import sqlite3

from .compiled_scenario import APPLIED_PLACEMENTS
from .diagnostics import ProjectIssue, ProjectReport
from .operation_execution import OperationExecution
from .operation_outputs import OperationOutputs
from .project_operations import _locked_inputs, _report_for_inputs


def build_project_operation(store, identity, operation_id):
    outputs = OperationOutputs(store, identity)
    execution = OperationExecution(outputs)
    request = {"method": "POST", "path": f"/projects/{identity['project_id']}/build"}
    previous = execution.begin(operation_id, request)
    if previous is not None:
        return previous
    try:
        with _locked_inputs(store, identity) as (folder, state, inputs):
            from .mesh_state import require_mesh_write
            require_mesh_write(store.root / identity["project_id"])
            report = _report_for_inputs(identity, folder, state, inputs, compile_scenario=True)
            files = [(report["compiled_scenario"], "compiled_scenario", "application/json")] if report["valid"] else []
            if report.get("applied_placements_sha256"):
                files.append((APPLIED_PLACEMENTS, "applied_placements", "application/toml"))
            return outputs.publish(operation_id, request, report, files,
                input_revision=inputs["input_revision"], input_hash=inputs["input_hash"],
                checkpoint_keys=("compiled",) if report["valid"] else ())
    except Exception:
        failure = ProjectReport("scenario_build", (ProjectIssue("scenario.toml",
            "build_execution_failed", "Compilation did not publish its outputs. Inspect server diagnostics and start a new build."),)).to_dict()
        try:
            execution.fail(operation_id, failure)
        except (OSError, sqlite3.Error):
            # Preserve the original failure if storage also prevents journaling.
            # A surviving running reservation still prevents automatic reexecution.
            pass
        raise
