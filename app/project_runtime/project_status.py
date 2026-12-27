"""Discover persisted state and actual worker prerequisites without doing work.

Storage status does not start a worker. Worker status extends it with the same
in-memory guards used by planner calls. Readiness is prerequisite discovery,
not a promise that future parameters, external services or file validation pass.
"""
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.output_files import file_identity, read_published_json
from cisei_lib.project_io.project_operations import _locked_inputs
from cisei_lib.project_io.project_close import check_unfinished, CloseBlocked
from cisei_lib.project_io.mesh_state import pending_state
from cisei_lib.project_io.operation_execution import OperationExecution
from .guards import operation_prerequisite, planner_state_issue
from .planning_checkpoints import planning_summary


PLANNER_CALLS = {
    "build_candidate_edges": ("post", "candidate_edges/build", "candidates"),
    "get_candidate_edges": ("get", "candidate_edges", "inspect"),
    "compute_metrics": ("post", "{planner}/metrics/compute", "compute"),
    "get_metrics": ("get", "{planner}/metrics", "get_metrics"),
    "solve": ("post", "{planner}/solution/solve", "solve"),
    "get_solution": ("get", "{planner}/solution", "get_solution"),
    "load_failure_scenarios": ("post", "{planner}/solution/load-failure-scenarios", "get_solution"),
    "build_failure_scenarios": ("post", "{planner}/solution/build-failure-scenarios", "get_solution"),
    "simulate_failures": ("post", "{planner}/solution/simulate-failures", "get_solution"),
    "paths_with_failures": ("post", "{planner}/solution/paths-with-failures", "get_solution"),
    "evaluate_paths": ("post", "{planner}/solution/evaluate-paths", "get_solution"),
    "optimize_parents": ("post", "mesh/solution/optimize-parents", "get_solution"),
    "remove_unused_repeaters": ("post", "mesh/remove_unused_repeaters", "prune"),
}


def _card(project_id, method, path, scope, issue=None):
    return {"implemented": True, "method": method.upper(), "path": f"/projects/{project_id}/{path}",
            "scope": scope, "ready": issue is None,
            "requires": [{"code": issue[0], "message": issue[1]}] if issue else []}


def storage_status(store, identity):
    outputs = OperationOutputs(store, identity)
    OperationExecution(outputs).reconcile_background()
    with _locked_inputs(store, identity) as (folder, _, inputs):
        compiled = outputs.checkpoint_manifest("compiled")
        compiled_issue = ("compiled_scenario_missing", "Build or restore the compiled scenario before activation.")
        compiled_hash = None
        if compiled:
            inventory = compiled["outputs"]
            descriptor = next((item for item in inventory["files"] + inventory.get("requires", []) if item["role"] == "compiled_scenario"), None)
            current = {key: inventory[key] for key in ("project_id", "input_revision", "input_hash")} == inputs
            if descriptor and current and (folder / "compiled_scenario.json").is_file():
                if file_identity(outputs.destination("compiled_scenario.json")) == (descriptor["size"], descriptor["sha256"]):
                    compiled_hash, compiled_issue = descriptor["sha256"], None
                else:
                    compiled_issue = ("invalid_compiled_scenario", "Compiled file no longer matches its published version.")
            elif not current:
                compiled_issue = ("compiled_scenario_outdated", "Build or restore compilation matching synchronized inputs.")
        saved = outputs.checkpoint_manifest("planning")
        summary = None
        if saved and compiled_hash:
            header = saved["outputs"]
            if {key: header[key] for key in ("project_id", "input_revision", "input_hash")} == inputs:
                summary = header.get("state", {}).get("planning")
                if summary is None:
                    descriptor = next((item for item in header["files"] if item["role"] == "planning_checkpoint"), None)
                    if descriptor:
                        document = read_published_json(outputs, descriptor)
                        summary = {key: document.get(key) for key in ("planner", "boundary", "batch", "compiled_sha256")}
                if summary and summary["compiled_sha256"] != compiled_hash:
                    summary = None
        features = outputs.checkpoint_manifest("features") is not None
        result_exists = (folder / "result.json").is_file()
        inputs_issue = None if inputs["input_hash"] else ("inputs_not_synced", "Synchronize project inputs first.")
        fresh = not any(outputs.checkpoint_manifest(key) for key in ("compiled", "planning", "features")) and not (folder / "compiled_scenario.json").exists()
        close_issue = None
        connection = outputs._connection()
        try:
            check_unfinished(connection)
        except CloseBlocked as exc:
            close_issue = (exc.code, str(exc))
        finally:
            connection.close()
    project_id = identity["project_id"]
    proposal = pending_state(store, identity)
    decision = proposal["state"] == "awaiting_decision"
    unknown = ("runtime_not_inspected", "Activate the project or inspect status through its worker session.")
    operations = {
        "sync": _card(project_id, "post", "sync", "storage"),
        "validate": _card(project_id, "post", "validate", "storage"),
        "build": _card(project_id, "post", "build", "storage", inputs_issue),
        "restore": _card(project_id, "post", "restore", "storage", inputs_issue or (None if fresh else ("restore_target_not_empty", "Restoration requires new server storage."))),
        "activate": _card(project_id, "post", "activate", "worker", compiled_issue),
        "close": _card(project_id, "post", "close", "worker", close_issue or unknown),
        "consolidate_placements": _card(project_id, "post", "antenna_placements/consolidate", "worker", unknown),
    }
    operations["close"]["checks_on_call"] = ["no unfinished operations", "current input/output inventory acknowledgement", "local saved files and completed receipts (SDK)", "resource cleanup"]
    for planner in ("graph", "cell", "mesh"):
        for name, (method, path, _) in PLANNER_CALLS.items():
            if name in {"remove_unused_repeaters", "optimize_parents"} and planner != "mesh":
                continue
            card = _card(project_id, method, path.format(planner=planner), "worker", unknown)
            if "candidate_edges" in path:
                card["parameters"] = {"planner": planner}
            operations[f"{planner}.{name}"] = card
    operations["cell.tune_sectors"] = _card(project_id, "post", "cell/sectors/tune", "worker", unknown)
    operations["cell.reset_sector_orientations"] = _card(project_id, "post", "cell/sectors/reset", "worker", unknown)
    operations["cell.evaluate"] = _card(project_id, "post", "cell/evaluation", "worker", unknown)
    operations["mesh.add_repeaters"] = _card(project_id, "post", "mesh/add_repeaters", "worker", unknown)
    for name, method, path, scope in (
        ("expand", "post", "mesh/expansions", "worker"),
        ("propose_link", "post", "mesh/proposals", "worker"),
        ("apply_proposal", "post", "mesh/proposals/{proposal_id}/apply", "worker"),
        ("discard_proposal", "post", "mesh/proposals/{proposal_id}/discard", "storage"),
        ("get_proposal", "get", "mesh/proposal", "storage"),
        ("search_options", "get", "mesh/search-options", "worker"),
        ("path_options", "get", "mesh/path-options", "worker")):
        path = path.replace("{proposal_id}", proposal.get("proposal_id") or "{proposal_id}")
        blocked = unknown if scope == "worker" else None
        if name in {"apply_proposal", "discard_proposal"} and not decision:
            blocked = ("proposal_not_pending", "No link proposal awaits a decision.")
        operations[f"mesh.{name}"] = _card(project_id, method, path, scope, blocked)
    if decision:
        for name in ("sync", "build"):
            operations[name].update(ready=False, requires=[{"code": "proposal_decision_required", "message": "Apply or discard the pending proposal first."}])
    for planner in ("graph", "cell", "mesh"):
        card = _card(project_id, "get", f"{planner}/result", "storage",
            None if result_exists else ("result_missing", "No saved result is present."))
        card["checks_on_call"] = ["result syntax", "planner", "input identity", "compiled identity", "requested parameter hash"]
        operations[f"{planner}.get_result"] = card
    return {"valid": True, "stage": "project_status", "scope": "storage", **inputs,
            "compiled_sha256": compiled_hash,
            "active": None, "saved_boundary": summary["boundary"] if summary else "compiled" if compiled_hash else "inputs" if inputs["input_hash"] else "empty",
            "stored": {"compiled": compiled_issue is None, "features": features, "planning": summary},
            "pending_proposal": proposal,
            "operations": operations,
            "unsupported": ["Advanced Mesh SDK v2 wrappers and optional UI tools (steps 5.3-5.5)"]}


async def worker_status(runtime, store, identity):
    if runtime.project_lock.locked():
        data = await run_in_threadpool(storage_status, store, identity)
        active = runtime.active_project
        data.update(scope="worker", active=active is not None and active["project_id"] == identity["project_id"],
                    active_project_id=active["project_id"] if active else None,
                    current=None, operation_running=True)
        for card in data["operations"].values():
            if card["scope"] == "worker":
                card.update(ready=False, requires=[{"code": "project_busy", "message": "A worker operation is running; inspect its operation ID for completion."}])
        return data
    async with runtime.project_lock:
        data = await run_in_threadpool(storage_status, store, identity)
        try:
            issue = await operation_prerequisite(runtime, store, identity, allow_pending=True)
        except HTTPException as exc:
            detail = exc.detail
            issue = (detail["code"], detail["message"])
        project_id = identity["project_id"]
        active = runtime.active_project
        owns = active is not None and active["project_id"] == project_id
        data.update(scope="worker", active=owns, active_project_id=active["project_id"] if active else None,
                    current=planning_summary(runtime, project_id) if owns else None, operation_running=False)
        for key, card in data["operations"].items():
            if key == "activate":
                blocked = issue if active is not None else None
                if blocked:
                    card.update(ready=False, requires=[{"code": blocked[0], "message": blocked[1]}])
                continue
            if key == "close":
                blocked = issue if (active is not None and not owns) or (issue and issue[0] == "project_busy") else None
                if not blocked and card["requires"] and card["requires"][0]["code"] == "project_busy":
                    blocked = (card["requires"][0]["code"], card["requires"][0]["message"])
            elif card["scope"] != "worker":
                continue
            else:
                blocked = issue
                if not blocked and "." in key:
                    planner, name = key.split(".", 1)
                    if name in {"tune_sectors", "reset_sector_orientations"}:
                        stage = "tune"
                    elif name == "evaluate":
                        stage = "get_solution"
                    else:
                        stage = PLANNER_CALLS.get(name, (None, None, "prepare"))[2]
                    pending = data["pending_proposal"]["state"] == "awaiting_decision"
                    readonly = name in {"get_metrics", "get_solution", "get_candidate_edges", "path_options", "search_options"}
                    if pending and not readonly and name != "apply_proposal":
                        blocked = ("proposal_decision_required", "Apply or discard the pending proposal first.")
                    if name == "apply_proposal" and not pending:
                        blocked = ("proposal_not_pending", "No link proposal awaits a decision.")
                    if name in {"path_options", "propose_link"} and project_id not in runtime.mesh_planners:
                        blocked = ("mesh_expansion_required", "Complete a Mesh batch first.")
                    blocked = blocked or planner_state_issue(runtime, project_id, planner, stage)
                    if name == "tune_sectors" and not blocked:
                        card["parameters"] = {"primary_tech": runtime.cell_planners[project_id].primary_tech}
            card.update(ready=blocked is None, requires=[{"code": blocked[0], "message": blocked[1]}] if blocked else [])
        return data
