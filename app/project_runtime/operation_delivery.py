"""One execution/publication boundary for SDK v2 planning mutations.

Own worker serialization, operation identity and one atomic artifact inventory.
Planner adapters supply the action. Feature files and planning checkpoints use
their own serializers and share the same publication/completion boundary.
"""
import logging
import sqlite3
from uuid import uuid4

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from cisei_lib.project_io.operation_execution import OperationExecution, OperationConflict
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.project_operations import _locked_inputs
from .feature_artifacts import prepare_feature_artifacts
from .planning_checkpoints import prepare_planning_artifacts, planning_summary
from .guards import operation_failure

logger = logging.getLogger(__name__)


async def run_project_operation(runtime, store, identity, operation_id, request, action, *, stage,
                                capture_planning=True, artifact_files=(), reserved=False,
                                extra_checkpoint_keys=(), extra_state=None, commit=None):
    """Execute once and publish the exact current durable state before return."""
    operation_id = operation_id or uuid4().hex
    try:
        outputs = await run_in_threadpool(OperationOutputs, store, identity)
        execution = OperationExecution(outputs)
        previous = None if reserved else await run_in_threadpool(execution.begin, operation_id, request)
    except OperationConflict as exc:
        raise HTTPException(409, detail={"code": exc.code, "message": str(exc)}) from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(500, detail={"code": "project_storage_error",
            "message": "Could not reserve the project operation"}) from exc
    if previous is not None:
        return previous
    async with runtime.project_lock:
        try:
            try:
                response = await action()
            except HTTPException:
                raise
            except Exception:
                logger.exception("Project operation failed")
                response = operation_failure(("project_operation_failed",
                    "Operation failed. Safe reusable records are included in its outputs."), stage=stage)
            if commit is not None:
                return await run_in_threadpool(commit, operation_id, request, response["data"])
            return await run_in_threadpool(publish_project_operation, runtime, store, identity,
                operation_id, request, response["data"], capture_planning=capture_planning,
                artifact_files=artifact_files, extra_checkpoint_keys=extra_checkpoint_keys,
                extra_state=extra_state)
        except Exception as exc:
            logger.exception("Project operation output publication failed")
            failure = operation_failure(("operation_persistence_failed",
                "Operation did not publish its checkpoint. Inspect server diagnostics."), stage=stage)["data"]
            try:
                await run_in_threadpool(execution.fail, operation_id, failure)
            except (OSError, sqlite3.Error):
                pass
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(500, detail={"code": "project_storage_error",
                "message": "Could not persist operation outputs"}) from exc


def publish_project_operation(runtime, store, identity, operation_id, request, report, *,
                              capture_planning=True, artifact_files=(), extra_checkpoint_keys=(),
                              extra_state=None, locked_inputs=None, new_compilation=False):
    """Commit all generated files and state pointers under the input lock.

    Decision handlers pass their already-held input lock so reading the pending
    proposal and publishing its decision are one storage-side critical section.
    """
    from contextlib import nullcontext
    outputs = OperationOutputs(store, identity)
    active = runtime.active_project
    cache = runtime.feature_caches.get(identity["project_id"]) if active and active["project_id"] == identity["project_id"] else None
    response = {"data": report}
    with (nullcontext(locked_inputs) if locked_inputs is not None else _locked_inputs(store, identity)) as (_, _, current):
        used = active if active and active["project_id"] == identity["project_id"] else current
        files, dependencies = prepare_feature_artifacts(outputs, cache)
        keys = ["features"] if cache is not None else []
        if current == used and capture_planning:
            planning, required, planning_keys = prepare_planning_artifacts(runtime, outputs, current,
                proposal=(extra_state or {}).get("proposal"), new_compilation=new_compilation)
            files.extend(planning)
            dependencies.extend(required)
            keys.extend(planning_keys)
        if response["data"].get("valid"):
            files.extend(artifact_files)
            keys.extend(extra_checkpoint_keys)
        state = {"planning": planning_summary(runtime, identity["project_id"])} if "planning" in keys else {}
        if response["data"].get("valid") and extra_state:
            state.update(extra_state)
        return outputs.publish(operation_id, request, response["data"], files,
            requires=dependencies, checkpoint_keys=keys,
            checkpoint_state=state or None,
            **{key: used[key] for key in ("input_revision", "input_hash")})
