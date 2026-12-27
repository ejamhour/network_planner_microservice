"""Validate/rebind saved generated artifacts in isolated storage, then publish.

The destination is a newly created project with synchronized inputs. Source
files remain authoritative. All semantic checks use existing scenario/cache/
checkpoint loaders; neither the SDK nor restoration runs a planner algorithm.
"""
import json
import logging
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import tomlkit

from cisei_lib.project_io.diagnostics import ProjectIssue, ProjectReport
from cisei_lib.project_io.operation_execution import OperationExecution
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.output_files import file_identity, write_json_output, copy_output_file
from cisei_lib.project_io.restore_commit import begin_install
from cisei_lib.project_io.project_operations import _locked_inputs, load_project_scenario
from cisei_lib.project_io.project_store import ProjectStore
from cisei_lib.project_io.restore_archive import (
    RestoreInputError, artifact_object, descriptors, stage_restore_archive)
from cisei_lib.project_io.input_validation import validate_inputs
from cisei_lib.project_io.placements.syntax import placement_syntax_issues
from cisei_lib.project_io.placements import effective_placements
from cisei_lib.project_io.planning_results import load_planning_result
from cisei_lib.planners.shared.instance_validation import instance_issues
from .feature_artifacts import restore_features
from .planning_checkpoints import restore_planning, restore_mesh_preparation
from .execution import _fingerprint, mesh_execution_parameters

logger = logging.getLogger(__name__)


def _one(inventory, role):
    matches = [item for item in descriptors(inventory) if item["role"] == role]
    if len(matches) != 1:
        raise RestoreInputError("incomplete_saved_checkpoint", f"Checkpoint requires one {role} artifact")
    return matches[0]


def _copy_object(objects, outputs, item, files):
    target = outputs.destination(item["path"])
    target.parent.mkdir(parents=True, exist_ok=True)
    source = artifact_object(objects, item)
    shutil.copyfile(source, target)
    files[item["path"]] = (item["path"], item["role"], "application/toml"
        if item["role"] in {"placements", "applied_placements"} else "application/json")
    return target


def _rebind_result(result, old_inputs, inputs, original_compiled_hash, new_compiled_hash, *, solution_hash=None):
    run = result["project_run"]
    if (run["inputs"] != old_inputs or run["planner"] not in {"graph", "cell", "mesh"}
            or solution_hash is not None and run["parameter_hash"] != solution_hash
            or _fingerprint(run["parameters"]) != run["parameter_hash"]
            or run["parameters"]["compiled_sha256"] != original_compiled_hash):
        raise RestoreInputError("invalid_saved_result", "Saved result does not match its recorded provenance", "result.json")
    run["inputs"] = dict(inputs)
    run["parameters"]["compiled_sha256"] = new_compiled_hash
    run["parameter_hash"] = _fingerprint(run["parameters"])
    return run["parameter_hash"]


def _prepare_restore(stage_store, identity, inputs, manifest, objects):
    outputs = OperationOutputs(stage_store, identity)
    groups, files, keys, warnings = manifest["checkpoints"], {}, [], []
    restored = {"compiled": False, "features": False, "planning": False}
    compiled, original_compiled_hash, new_compiled_hash = None, None, None
    if "compiled" in groups:
        saved = groups["compiled"]
        if saved["input_hash"] != inputs["input_hash"]:
            warnings.append(ProjectIssue("compiled_scenario.json", "saved_inputs_changed",
                "Saved compilation/planning belongs to different inputs. Build the synchronized inputs again.", severity="warning"))
        else:
            item = _one(saved, "compiled_scenario")
            path = _copy_object(objects, outputs, item, files)
            compiled = json.loads(path.read_bytes())
            report = compiled.get("build_report", {})
            expected = {key: saved[key] for key in ("project_id", "input_revision", "input_hash")}
            if report.get("valid") is not True or report.get("inputs") != expected or item["path"] != "compiled_scenario.json":
                raise RestoreInputError("invalid_saved_compilation", "Saved compilation provenance does not match its publication", item["path"])
            from cisei_lib.project_io.placement_layers import inventory, layer_paths, artifacts
            layers = inventory(layer_paths(outputs.folder))
            legacy = report.pop("applied_placements_sha256", None)
            if legacy:
                matches = (len(layers) == 1 and layers[0]["level"] == 1
                           and layers[0]["sha256"] == legacy)
            else:
                matches = layers == report.get("placement_layers", [])
            if not matches:
                # Only the staged copy is obsolete. Keep synchronized layers and raw features.
                files.pop(item["path"])
                path.unlink()
                compiled = None
                warnings.append(ProjectIssue("compiled_scenario.json", "placement_layers_changed",
                    "Placement layers changed. Rebuild from synchronized files.", severity="warning"))
            else:
                original_compiled_hash = item["sha256"]
                files.update((entry[0], entry) for entry in artifacts(layers))
                if legacy:
                    report["placement_layers"] = layers
                report["inputs"] = dict(inputs)
                write_json_output(path, compiled)
                new_compiled_hash = file_identity(path)[1]
                keys.append("compiled")
                restored["compiled"] = True
    if "features" in groups:
        cache_inventory = groups["features"]
        _one(cache_inventory, "feature_cache_index")
        for item in descriptors(cache_inventory):
            if item["role"] in {"feature_cache", "feature_cache_index"}:
                _copy_object(objects, outputs, item, files)
        keys.append("features")
        restored["features"] = True
    planning = None
    if "planning" in groups and compiled is not None:
        saved = groups["planning"]
        if saved["input_hash"] == inputs["input_hash"]:
            item = _one(saved, "planning_checkpoint")
            candidate = json.loads(artifact_object(objects, item).read_bytes())
            old_inputs = {key: saved[key] for key in ("project_id", "input_revision", "input_hash")}
            if candidate.get("inputs") != old_inputs:
                raise RestoreInputError("invalid_saved_checkpoint", "Planning checkpoint provenance does not match its publication", item["path"])
            if candidate["compiled_sha256"] != original_compiled_hash:
                warnings.append(ProjectIssue(item["path"], "saved_compilation_changed",
                    "Planning checkpoint belongs to another compilation. Compilation was restored; planning must restart.", severity="warning"))
            else:
                planning = candidate
                for entry in descriptors(saved):
                    if entry["role"] == "mesh_proposal_state" and any(extra["file"]["role"] == "mesh_proposal_state" for extra in manifest["extras"]):
                        continue
                    if entry["role"] not in {"compiled_scenario", "feature_cache", "feature_cache_index", "applied_placements", "placement_layer"}:
                        _copy_object(objects, outputs, entry, files)
                planning["inputs"] = dict(inputs)
                planning["compiled_sha256"] = new_compiled_hash
                state = planning.get("execution")
                if state and state.get("solution_hash") is not None:
                    result_item = _one(saved, "result")
                    result_path = outputs.folder / result_item["path"]
                    result = json.loads(result_path.read_bytes())
                    run = result["project_run"]
                    if run["planner"] != planning["planner"]:
                        raise RestoreInputError("invalid_saved_result", "Saved result does not match its planning checkpoint", result_item["path"])
                    state["solution_hash"] = _rebind_result(result, old_inputs, inputs,
                        original_compiled_hash, new_compiled_hash, solution_hash=state["solution_hash"])
                    write_json_output(result_path, result)
                write_json_output(outputs.folder / item["path"], planning)
                keys.append("planning")
                restored["planning"] = True
    for extra in manifest["extras"]:
        item = extra["file"]
        if item["path"] not in files and extra["input_hash"] == inputs["input_hash"]:
            if compiled is None:
                continue
            if item["role"] == "result":
                result = json.loads(artifact_object(objects, item).read_bytes())
                if result["project_run"]["parameters"]["compiled_sha256"] != original_compiled_hash:
                    warnings.append(ProjectIssue(item["path"], "saved_result_compilation_changed",
                        "Saved result belongs to another compilation and was not installed as current output.", severity="warning"))
                    continue
                path = _copy_object(objects, outputs, item, files)
                _rebind_result(result, {"project_id": manifest["source_project_id"], "input_revision": extra["input_revision"], "input_hash": extra["input_hash"]},
                               inputs, original_compiled_hash, new_compiled_hash)
                write_json_output(path, result)
            else:
                _copy_object(objects, outputs, item, files)
    if not files:
        if groups:
            warnings.append(ProjectIssue("compiled_scenario.json", "rebuild_required",
                "No matching operational artifacts were restored. Build the synchronized inputs.", severity="warning"))
        else:
            raise RestoreInputError("no_saved_artifacts", "No completed generated-artifact deliveries were found")
    if "outputs/mesh/proposal.json" in files:
        keys.append("mesh_proposal")
    roles = {entry[1] for entry in files.values()}
    restored.update(proposal="mesh_proposal_state" in roles, result="result" in roles, placements=bool({"placement_layer", "placements"} & roles),
                    mesh_preparation="mesh_preparation" in roles)
    return list(files.values()), keys, restored, warnings, planning


def restore_project_archive(store, identity, operation_id, payload):
    """Return a structured restoration report and normal automatic-download inventory."""
    outputs = OperationOutputs(store, identity)
    execution = OperationExecution(outputs)
    with TemporaryDirectory(prefix=".restore-", dir=outputs.directory) as temporary:
        root = Path(temporary)
        objects = root / "objects"
        objects.mkdir()
        manifest, manifest_hash = stage_restore_archive(payload, objects)
        request = {"method": "POST", "path": f"/projects/{identity['project_id']}/restore", "manifest_sha256": manifest_hash}
        previous = execution.begin(operation_id, request)
        if previous is not None:
            return previous
        try:
            with _locked_inputs(store, identity) as (folder, _, inputs):
                if any(outputs.checkpoint_manifest(key) is not None for key in ("compiled", "planning", "features")) or (folder / "compiled_scenario.json").exists():
                    raise RestoreInputError("restore_target_not_empty", "Restore into a new server project after synchronizing its inputs")
                if not inputs["input_hash"]:
                    raise RestoreInputError("inputs_not_synced", "Synchronize source inputs before restoring generated artifacts")
                syntax = validate_inputs(folder)
                if not syntax["valid"]:
                    return outputs.publish(operation_id, request, {**syntax, "stage": "project_restore", **inputs}, [],
                        input_revision=inputs["input_revision"], input_hash=inputs["input_hash"])
                stage_store = ProjectStore(root / "validated")
                stage_directory = stage_store.root / identity["project_id"]
                stage_directory.mkdir(parents=True)
                workspace = outputs.directory / "workspace"
                if any(path.resolve() != path.absolute() for path in workspace.rglob("*")):
                    raise RestoreInputError("invalid_project_workspace", "Project inputs must not contain filesystem aliases")
                shutil.copytree(workspace, stage_directory / "workspace")
                with sqlite3.connect(outputs.directory / ".sync.sqlite") as source, sqlite3.connect(stage_directory / ".sync.sqlite") as target:
                    source.backup(target)
                files, keys, restored, warnings, planning = _prepare_restore(stage_store, identity, inputs, manifest, objects)
                staged = OperationOutputs(stage_store, identity)
                report = {**ProjectReport("project_restore", tuple(warnings)).to_dict(), **inputs,
                          "source_project_id": manifest["source_project_id"], "restored": restored,
                          "boundary": planning["boundary"] if planning else "compiled" if restored["compiled"] else "inputs",
                          "next_action": "activate" if restored["compiled"] else "build",
                          "status_path": f"/projects/{identity['project_id']}/status"}
                state = None if planning is None else {"planning": {
                    "planner": planning["planner"], "boundary": planning["boundary"],
                    "batch": planning["batch"], "compiled_sha256": planning["compiled_sha256"],
                    "candidate_count": len(planning["candidates"]), "metric_count": len(planning["metrics"]),
                    "metrics_ready": bool(planning["execution"] and planning["execution"]["metrics_ready"]),
                    "solution_available": bool(planning["execution"] and planning["execution"]["solution_hash"])}}
                if state is not None:
                    state["planning"]["solution_hash"] = planning["execution"]["solution_hash"] if planning["execution"] else None
                if "mesh_proposal" in keys:
                    from .mesh_operations import validate_proposal_document
                    pointer = json.loads((staged.folder / "outputs/mesh/proposal.json").read_bytes())
                    if pointer["state"] not in {"none", "awaiting_decision", "applied", "discarded", "unavailable"}:
                        raise RestoreInputError("invalid_saved_proposal", "Invalid proposal decision state")
                    if pointer.get("proposal_id"):
                        staged._operation_id(pointer["proposal_id"])
                        artifact = f"outputs/mesh/proposals/{pointer['proposal_id']}/proposal.json"
                        if pointer["artifact"] != artifact:
                            raise RestoreInputError("invalid_saved_proposal", "Invalid proposal artifact reference")
                        if artifact not in {name for name, _, _ in files}:
                            raise RestoreInputError("invalid_saved_proposal", "Referenced proposal artifact is missing")
                        document = json.loads((staged.folder / artifact).read_bytes())
                        if document["proposal_id"] != pointer["proposal_id"]:
                            raise RestoreInputError("invalid_saved_proposal", "Proposal identifier and decision reference disagree")
                        validate_proposal_document(document, inputs["input_hash"])
                        if pointer["state"] == "awaiting_decision" and document["candidate"] is None:
                            raise RestoreInputError("invalid_saved_proposal", "Pending proposal has no computed candidate")
                    state = {**(state or {}), "proposal": pointer}
                validated = staged.publish(operation_id, request, report, files,
                    input_revision=inputs["input_revision"], input_hash=inputs["input_hash"], checkpoint_keys=keys, checkpoint_state=state)
                if restored["compiled"]:
                    loaded, scenario = load_project_scenario(stage_store, identity)
                    if not loaded["valid"] or instance_issues(scenario.site_nodes) or scenario.validate():
                        raise RestoreInputError("invalid_saved_compilation", "Saved scenario fails server-side instance/reference validation", "compiled_scenario.json")
                if restored["features"]:
                    restore_features(staged)
                if restored["planning"]:
                    prepared = restore_planning(inputs, staged, stage_store, identity, scenario, loaded["compiled_sha256"])
                    if prepared is None:
                        raise RestoreInputError("invalid_saved_checkpoint", "Saved planning state could not be reconstructed")
                    if prepared["state"] and prepared["state"].solution_hash:
                        result = json.loads((staged.folder / "result.json").read_bytes())
                        graph_result = prepared["graph"].to_result_dict(include_features=False)
                        if any(graph_result[key] != result[key] for key in ("planned_nodes", "planned_edges")):
                            raise RestoreInputError("invalid_saved_result", "Saved solution graph and result disagree", "result.json")
                        parameters = result["project_run"]["parameters"]
                        actual = {"planner": planning["planner"],
                            "candidates": prepared["options"].model_dump(),
                            "candidate_hash": _fingerprint(sorted([list(edge) for edge in prepared["graph"].candidate_edges])),
                            "metric_hash": _fingerprint(sorted([[a, b, value] for (a, b), value in prepared["graph"].edge_metrics.items()])),
                            "metric_requests": prepared["state"].metric_requests,
                            "effective_placements_hash": _fingerprint(effective_placements(prepared["graph"].scenario))}
                        if planning["planner"] == "mesh":
                            actual["mesh"] = mesh_execution_parameters(prepared["mesh"])
                        if any(parameters.get(key) != value for key, value in actual.items()):
                            raise RestoreInputError("invalid_saved_result", "Saved result parameters disagree with the checkpoint", "result.json")
                for name, role, _ in files:
                    path = staged.folder / name
                    if role == "placements":
                        document = tomlkit.parse(path.read_text(encoding="utf-8")).unwrap()
                        if placement_syntax_issues(document):
                            raise RestoreInputError("invalid_saved_placements", "Saved placement output is malformed", name)
                        if planning is not None and name == planning.get("placements_file") and document != effective_placements(prepared["graph"].scenario):
                            raise RestoreInputError("invalid_saved_placements", "Saved placements disagree with effective planning state", name)
                    elif role == "result":
                        result = json.loads(path.read_bytes())
                        checked = load_planning_result(stage_store, identity, planner=result["project_run"]["planner"])
                        if not checked["valid"]:
                            raise RestoreInputError("invalid_saved_result", "Saved result failed server-side provenance validation", name)
                    elif role == "mesh_preparation" and (planning is None or planning["planner"] != "mesh"):
                        result = json.loads(path.read_bytes())
                        network = result["mesh_network"]
                        controls = {key: network[key] for key in ("parent_candidates", "corridor_m", "final_degree", "segment_threshold", "assume_symmetric_features") if key in network}
                        restore_mesh_preparation(stage_store, identity, inputs, scenario, controls, result)
                destinations = [(staged.folder / name, outputs.destination(name)) for name, role, _ in files if role != "placement_layer"]
                if any(target.exists() for _, target in destinations):
                    raise RestoreInputError("restore_output_conflict", "Restore would overwrite an existing server file")
                applied = []
                marker = begin_install(outputs, operation_id, [item for item in validated["outputs"]["files"]
                    if item["role"] != "placement_layer"])
                committed = False
                try:
                    for source, target in destinations:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        applied.append(target)
                        copy_output_file(source, target)
                    response = outputs.publish(operation_id, request, report, files,
                        input_revision=inputs["input_revision"], input_hash=inputs["input_hash"], checkpoint_keys=keys, checkpoint_state=state)
                    committed = True
                    marker.unlink(missing_ok=True)
                    return response
                except Exception:
                    if not committed:
                        for target in reversed(applied):
                            target.unlink(missing_ok=True)
                        marker.unlink(missing_ok=True)
                    raise
        except (RestoreInputError, ValueError, KeyError, TypeError) as exc:
            logger.debug("Saved artifact restoration rejected", exc_info=True)
            issue = ProjectIssue(getattr(exc, "file", ".restore-manifest.json"),
                getattr(exc, "code", "invalid_saved_artifact"),
                str(exc) if isinstance(exc, RestoreInputError) else "Saved artifacts failed server-side restoration validation")
            report = ProjectReport("project_restore", (issue,)).to_dict()
            # Failed validation has no generated state to install, but remains recoverable.
            with _locked_inputs(store, identity) as (_, _, inputs):
                required = []
                if getattr(exc, "code", None) == "restore_target_not_empty":
                    current = [outputs.checkpoint_manifest(key) for key in ("planning", "compiled", "features")]
                    current = [saved for saved in current if saved is not None and
                        {key: saved["outputs"][key] for key in ("project_id", "input_revision", "input_hash")} == inputs]
                    if current:
                        required = descriptors(max(current, key=lambda saved: saved["outputs"]["sequence"])["outputs"])
                return outputs.publish(operation_id, request, {**report, **inputs}, [],
                    input_revision=inputs["input_revision"], input_hash=inputs["input_hash"], requires=required)
        except Exception:
            execution.fail(operation_id, ProjectReport("project_restore", (ProjectIssue(
                ".restore-manifest.json", "restore_storage_failed", "Restoration did not finish publishing; inspect server diagnostics."),)).to_dict())
            raise
