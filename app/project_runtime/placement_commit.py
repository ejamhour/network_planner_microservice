"""Apply generated Graph and Cell orientations through the normal scenario compiler."""
from pathlib import Path
from tempfile import TemporaryDirectory

import tomlkit

from app.planning_support import CandidateEdgeBuildBody, CellPlanner, _table_records, _build_candidate_edge_planner
from cisei_lib.project_io.compiled_scenario import build_scenario, load_compiled_scenario
from cisei_lib.project_io.diagnostics import ProjectValidationError
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.output_files import copy_output_file, file_identity
from cisei_lib.project_io.project_operations import _locked_inputs
from .guards import operation_failure
from .operation_delivery import publish_project_operation
from .planning_checkpoints import CHECKPOINT
from cisei_lib.project_io.placement_layers import artifacts, layer_name, layer_paths


def commit_placements(runtime, store, identity, operation_id, request, report, *,
                           rotations=None, candidate_options=None, prune_empty=False, site_ids=None):
    """Publish compilation, candidates and placement outputs under the input lock."""
    with _locked_inputs(store, identity) as locked:
        folder, _, inputs = locked
        outputs = OperationOutputs(store, identity)
        compiled = outputs.destination("compiled_scenario.json")
        if inputs != runtime.active_project or file_identity(compiled)[1] != runtime.active_compiled_hash:
            report = operation_failure(("active_compiled_outdated", "Reload the current compilation before changing placements."),
                                       stage=report["stage"])["data"]
            return publish_project_operation(runtime, store, identity, operation_id, request, report,
                                             capture_planning=False, locked_inputs=locked)
        paths = [compiled, outputs.destination(CHECKPOINT)]
        if rotations:
            name = layer_name(max(layer_paths(folder), default=0) + 1)
            applied = outputs.destination(name)
            paths.append(applied)
            report["placement_layer"] = name
        with TemporaryDirectory(prefix=".placement-compile-", dir=outputs.directory) as work:
            work = Path(work)
            staged = work / compiled.name
            proposed = None
            if rotations:
                proposed = work / applied.name
                proposed.write_text(tomlkit.dumps({"placements": rotations}), encoding="utf-8")
            try:
                built = build_scenario(folder, return_report=True, input_identity=inputs,
                                       destination=staged, pending_layer=proposed)
            except ProjectValidationError as exc:
                return publish_project_operation(runtime, store, identity, operation_id, request,
                    exc.to_dict(), capture_planning=False, locked_inputs=locked)
            scenario = load_compiled_scenario(staged)
            options = CandidateEdgeBuildBody.model_validate(candidate_options.model_dump())
            if options.planner == "graph":
                cell = None
                graph = _build_candidate_edge_planner(scenario, options)
                report["candidate_edges"] = len(graph.candidate_edges)
            else:
                cell = CellPlanner(scenario, primary_tech=candidate_options.primary_tech)
                settings = options.model_dump(include={"sector_aware", "limit_m", "degree"})
                cell.build_primary_candidates(**settings)
                if prune_empty:
                    cell.prune_empty_sectors(site_ids=site_ids, apply=True)
                    cell.build_primary_candidates(**settings)
                if "rotation" in report:
                    report.update(candidate_edges=len(cell.graph.candidate_edges),
                                  sectors=_table_records(cell.sector_candidate_table()),
                                  prune=_table_records(cell.prune_empty_sectors(site_ids=site_ids)))
                graph = cell.graph
            report.update(issues=built["issues"], compiled_scenario=compiled.name,
                          placement_layers=built["placement_layers"])
            backups = {}
            for index, path in enumerate(paths):
                if path.is_file():
                    backups[path] = work / f"before-{index}"
                    copy_output_file(path, backups[path])
            project_id = identity["project_id"]
            state = {"planning_scenarios": scenario, "cell_planners": cell,
                     "planning_planners": graph, "candidate_options": options, "planning_runs": None}
            previous = {name: getattr(runtime, name).get(project_id) for name in state}
            previous_hash = runtime.active_compiled_hash
            try:
                copy_output_file(staged, compiled)
                if proposed:
                    copy_output_file(proposed, applied)
                runtime.active_compiled_hash = file_identity(compiled)[1]
                for name, value in state.items():
                    if value is None:
                        getattr(runtime, name).pop(project_id, None)
                    else:
                        getattr(runtime, name)[project_id] = value
                return publish_project_operation(runtime, store, identity, operation_id, request, report,
                    locked_inputs=locked, new_compilation=True,
                    artifact_files=artifacts(built["placement_layers"]))
            except Exception:
                runtime.active_compiled_hash = previous_hash
                for name, value in previous.items():
                    if value is None:
                        getattr(runtime, name).pop(project_id, None)
                    else:
                        getattr(runtime, name)[project_id] = value
                for path in paths:
                    if path in backups:
                        copy_output_file(backups[path], path)
                    else:
                        path.unlink(missing_ok=True)
                raise
