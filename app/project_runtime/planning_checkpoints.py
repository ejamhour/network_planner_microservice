"""JSON checkpoints for the supported, completed SDK v2 planning boundaries.

Capture effective instances, ordered candidates, completed scalar costs and
readiness. Cell adds rotation state; Mesh adds its existing expansion report
and execution controls, never the full pole inventory. Restore builds ordinary
planner objects from records without RF calls, tuning, search or solving. Raw
features have their separate chunk contract; no Python objects are pickled.
"""
from cisei_lib.project_io.activation_timing import activation_stage, timed_activation
from dataclasses import asdict
from math import isfinite
import re

from app.planning_support import CandidateEdgeBuildBody, CandidateTuneBody, MetricComputeBody
from cisei_lib.planners import GraphPlanner, CellPlanner, PlanningScenario
from cisei_lib.planners.graph.geo_rpl_agnostic import GeoRPL
from cisei_lib.planners.mesh.mesh_planner import MeshPlanner
from cisei_lib.project_io.mesh_inputs import prepare_mesh_inputs
from cisei_lib.project_io.operation_outputs import OutputIsInput
from cisei_lib.project_io.output_files import (file_identity, read_published_json,
    write_json_output, verified_published_file, restore_published_file)
from cisei_lib.project_io.placements import save_placements
from cisei_lib.project_io.compiled_scenario import read_project_equipment

CHECKPOINT = "outputs/planning/checkpoint.json"
MESH_REPORT = "outputs/mesh_preparation.json"
PLACEMENTS = "outputs/antenna_placements.toml"


def project_equipment(runtime, outputs):
    """Cache the validated static inventory for this active compiled project.

    Avoid rereading the potentially large compiled JSON and equipment CSV at
    every output boundary. Activation/close reset this worker-owned metadata.
    """
    if runtime.project_equipment is None:
        runtime.project_equipment = read_project_equipment(
            outputs.folder, runtime.planning_scenarios[outputs.project_id])
    return runtime.project_equipment


def _descriptor(publication, role):
    inventory = publication["outputs"]
    matches = [item for item in inventory["files"] + inventory.get("requires", []) if item["role"] == role]
    if len(matches) != 1:
        raise ValueError(f"Checkpoint requires exactly one {role} file")
    return matches[0]


def _solution_graph(graph):
    if graph.rpl is None:
        return None
    return GraphPlanner._json_value({
        "nodes": [{"id": node, "attrs": attrs} for node, attrs in graph.rpl.G_res.nodes(data=True)],
        "edges": [{"src": a, "dst": b, "attrs": attrs} for a, b, attrs in graph.rpl.G_res.edges(data=True)],
        "max_edge_metric": graph.last_max_edge_metric,
        "parent_set_size": graph.last_parent_set_size})


def _boundary(options, state, *, pruned=False, paused=False):
    return ("mesh_pruned" if pruned and state and state.solution_hash else
            "solution" if state and state.solution_hash else
            "metrics_complete" if state and state.metrics_ready else
            "metrics_partial" if state else
            "mesh_paused" if paused else
            "mesh_repeaters" if options is None else
            "cell_tuned" if isinstance(options, CandidateTuneBody) else "candidates")


def planning_summary(runtime, project_id):
    """Small state projection shared by checkpoints, publications and status."""
    from .execution import metric_progress, mesh_execution_parameters
    graph = runtime.planning_planners.get(project_id)
    options = runtime.candidate_options.get(project_id)
    mesh = runtime.mesh_planners.get(project_id)
    if graph is None or options is None and not (mesh and mesh.iterations):
        return None
    state = runtime.planning_runs.get(project_id)
    kind = options.planner if options else "mesh"
    pruned = bool(kind == "mesh" and mesh and mesh.pruned)
    return {"planner": kind, "boundary": _boundary(options, state, pruned=pruned, paused=bool(mesh and mesh.expansion_status == "paused")),
            "pruned": pruned,
            "mesh": mesh_execution_parameters(mesh) if kind == "mesh" else None,
            "candidate_count": len(graph.candidate_edges), "metric_count": len(graph.edge_metrics),
            "metrics_ready": bool(state and state.metrics_ready),
            "solution_available": bool(state and state.solution_hash),
            "solution_hash": state.solution_hash if state else None,
            "batch": metric_progress(state, len(graph.candidate_edges)) if state else None,
            "compiled_sha256": runtime.active_compiled_hash}


def prepare_planning_artifacts(runtime, outputs, inputs, *, proposal=None, new_compilation=False):
    """Write a complete current checkpoint; return files, dependencies and keys.

    Caller owns the worker and input locks. Invalid/outdated prerequisites have
    no new planning checkpoint. All destinations are checked before any writes.
    """
    project_id = inputs["project_id"]
    graph = runtime.planning_planners.get(project_id)
    if graph is None or runtime.active_project != inputs:
        return [], [], []
    options = runtime.candidate_options.get(project_id)
    mesh = runtime.mesh_planners.get(project_id)
    if options is None and not (mesh and mesh.iterations):
        return [], [], []
    kind = options.planner if options else "mesh"
    compiled = outputs.checkpoint_manifest("compiled")
    dependencies, files, keys = [], [], ["planning"]
    if not new_compilation and compiled and {key: compiled["outputs"][key] for key in ("project_id", "input_revision", "input_hash")} == inputs:
        reference = _descriptor(compiled, "compiled_scenario")
        compiled_hash = reference["sha256"]
        if compiled_hash != runtime.active_compiled_hash:
            return [], [], []
        dependencies.append(reference)
        dependencies.extend(item for item in compiled["outputs"]["files"] + compiled["outputs"].get("requires", [])
                            if item["role"] == "applied_placements")
    else:
        compiled_hash = file_identity(outputs.folder / "compiled_scenario.json")[1]
        files.append(("compiled_scenario.json", "compiled_scenario", "application/json"))
        keys.append("compiled")
    state = runtime.planning_runs.get(project_id)
    summary = planning_summary(runtime, project_id)
    document = {"format": "cisei-planning-checkpoint", "version": 1,
        "inputs": dict(inputs), "compiled_sha256": compiled_hash, "planner": kind,
        "boundary": summary["boundary"],
        "batch": summary["batch"],
        "attached_equipment": project_equipment(runtime, outputs),
        **graph_checkpoint(graph),
        "candidate_options": None if options is None else {
            "type": "tune" if isinstance(options, CandidateTuneBody) else "build",
            "values": options.model_dump(mode="json")},
        "execution": {k:v for k,v in asdict(state).items() if k != "metric_reuse_summary"} if state is not None else None,
        "metric_reuse": state.metric_reuse_summary if state is not None else None,
        "cell": None, "mesh": None}
    from cisei_lib.project_io.mesh_state import pending_state, PROPOSAL_POINTER
    decision = proposal or pending_state(outputs.store, {"project_id": outputs.project_id})
    document["proposal_state_file"] = PROPOSAL_POINTER if decision["state"] != "none" else None
    pending = outputs.checkpoint_manifest("mesh_proposal")
    if pending and pending["outputs"]["state"]["proposal"]["state"] == "awaiting_decision":
        dependencies.extend(item for item in pending["outputs"]["files"] + pending["outputs"].get("requires", [])
                            if item["role"] == "mesh_proposal" and item["path"] == pending["outputs"]["state"]["proposal"]["artifact"])
    if kind == "cell":
        cell = runtime.cell_planners[project_id]
        document["cell"] = {"primary_tech": cell.primary_tech, "rotations": dict(cell.sector_rotation_by_site)}
    mesh_result = None
    if kind == "mesh":
        mesh_result = mesh_report(mesh)
        mesh_result["attached_equipment"] = document["attached_equipment"]
        document["mesh"] = {"options": {key: value for key, value in mesh.request_options.items() if key != "poles"},
                            "candidates_built": mesh.candidates_built, "pruned": mesh.pruned,
                            "batch": getattr(mesh, "batch_state", None),
                            "final_threshold": getattr(mesh, "final_threshold", None)}
        files.append((MESH_REPORT, "mesh_preparation", "application/json"))
    if state is not None and state.solution_hash is not None:
        files.append(("result.json", "result", "application/json"))
    placements = PLACEMENTS
    try:
        outputs.destination(placements)
    except OutputIsInput:
        placements = "outputs/planning/antenna_placements.toml"
    document["placements_file"] = placements
    files.extend([(CHECKPOINT, "planning_checkpoint", "application/json"), (placements, "placements", "application/toml")])
    destinations = {name: outputs.destination(name) for name, _, _ in files}
    if mesh_result is not None:
        write_json_output(destinations[MESH_REPORT], mesh_result)
    save_placements(graph.scenario, destinations[placements])
    write_json_output(destinations[CHECKPOINT], document)
    return files, dependencies, keys


@timed_activation("Reconstruct saved graph")
def _restore_graph(document):
    graph = GraphPlanner(PlanningScenario.from_config_dict(document["scenario"]))
    candidates = [(row["src"], row["dst"]) for row in document["candidates"]]
    candidate_set = set(candidates)
    if len({frozenset(pair) for pair in candidates}) != len(candidates):
        raise ValueError("Duplicate checkpoint candidates")
    graph.set_candidate_edges(candidates, attrs_by_edge={
        (row["src"], row["dst"]): row["attrs"] for row in document["candidates"]})
    if type(document["candidates_built"]) is not bool:
        raise ValueError("Invalid candidate readiness")
    graph._candidates_built = document["candidates_built"]
    metrics = {}
    for row in document["metrics"]:
        pair, value = (row["src"], row["dst"]), row["metric"]
        if pair not in candidate_set or pair in metrics or isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
            raise ValueError("Invalid checkpoint metric")
        metrics[pair] = value
    graph.edge_metrics = metrics
    solution = document["solution"]
    if solution is not None:
        rpl = GeoRPL()
        if graph.rpl_nodes:
            rpl.set_nodes(graph.rpl_nodes)
            if metrics:
                rpl.set_edge_metrics(metrics)
        known = {node.node_id for node in graph.rpl_nodes}
        metric_pairs = {frozenset(pair) for pair in metrics}
        for row in solution["nodes"]:
            if row["id"] not in known or row["id"] in rpl.G_res:
                raise ValueError("Invalid checkpoint solution node")
            rank = row["attrs"].get("rank")
            if isinstance(rank, bool) or not isinstance(rank, (int, float)) or not isfinite(rank):
                raise ValueError("Invalid checkpoint solution rank")
            rpl.G_res.add_node(row["id"], **row["attrs"])
        for row in solution["edges"]:
            if row["src"] not in rpl.G_res or row["dst"] not in rpl.G_res or frozenset((row["src"], row["dst"])) not in metric_pairs:
                raise ValueError("Invalid checkpoint solution edge")
            rpl.G_res.add_edge(row["src"], row["dst"], **row["attrs"])
        graph.rpl = rpl
        graph.last_max_edge_metric = solution["max_edge_metric"]
        graph.last_parent_set_size = solution["parent_set_size"]
        GraphPlanner._saved_parent_graph(graph.to_result_dict(include_features=False))
    return graph


def restore_cached_solution(outputs, graph, parameter_hash, result):
    """Rehydrate an exact cached solve after recomputing unchanged metrics.

    Metric computation clears RPL state. Returning cached result tables alone
    would publish a solved checkpoint without its graph. Reuse the last matching
    immutable solution checkpoint, preserving the current candidates and costs.
    """
    connection = outputs._connection()
    try:
        row = connection.execute("SELECT response FROM publications WHERE json_extract(response, '$.outputs.state.planning.solution_hash')=? ORDER BY sequence DESC LIMIT 1", (parameter_hash,)).fetchone()
    finally:
        connection.close()
    if row is None:
        raise ValueError("Cached solution has no saved planning checkpoint")
    import json
    publication = json.loads(row[0])
    document = read_published_json(outputs, _descriptor(publication, "planning_checkpoint"))
    if document["execution"]["solution_hash"] != parameter_hash:
        raise ValueError("Cached solution identity mismatch")
    restored = _restore_graph(document)
    actual = restored.to_result_dict(include_features=False)
    if restored.rpl is None or any(actual[key] != result[key] for key in ("planned_nodes", "planned_edges")):
        raise ValueError("Cached solution checkpoint does not match its result")
    graph.rpl = restored.rpl
    graph.last_max_edge_metric = restored.last_max_edge_metric
    graph.last_parent_set_size = restored.last_parent_set_size


@timed_activation("Restore Mesh construction")
def restore_mesh_preparation(store, identity, inputs, base_scenario, options, report):
    """Reconstruct accepted expansion using current pole inputs, without search."""
    with activation_stage('Read and resolve Mesh pole inventory'):
        controls = prepare_mesh_inputs(store, identity, base_scenario, inputs, options)
    with activation_stage('Initialize Mesh planner and candidate poles'):
        mesh = MeshPlanner(base_scenario, geo=None, **controls)
    # Older checkpoints predate public pole-search controls. Their omitted
    # defaults already matched the engine; retain their recorded provenance.
    for name in ('sector_count', 'sector_poles', 'sector_bands', 'sector_exclusions',
                 'radius_min', 'radius_max', 'radius_percent', 'radius_increment',
                 'radius_poles', 'cone_angle', 'cone_poles'):
        if name not in options:
            mesh.request_options.pop(name, None)
    network = report["mesh_network"]
    if network.get("expansion_status") == "paused":
        with activation_stage('Restore paused Mesh expansion'):
            mesh.restore_expansion(network)
        mesh.expansion_status = "paused"
        mesh.expansion_fingerprint = network.get("expansion_fingerprint")
        mesh.expansion_scenario_fingerprint = network.get("expansion_scenario_fingerprint")
    else:
        with activation_stage('Load expanded Mesh network'):
            mesh.load_expanded_network(network)
    if not mesh.selected_poles <= mesh.poles.keys():
        raise ValueError("Saved expansion contains infrastructure absent from project inputs")
    return mesh


@timed_activation("Restore planning checkpoint")
def restore_planning(runtime_inputs, outputs, store, identity, base_scenario, compiled_hash):
    """Prepare restored objects privately; publish to runtime only after validation."""
    from .execution import ExecutionState
    publication = outputs.checkpoint_manifest("planning")
    if publication is None:
        return None
    header = publication["outputs"]
    if {key: header[key] for key in ("project_id", "input_revision", "input_hash")} != runtime_inputs:
        return None  # A new synchronized/compiled revision starts fresh.
    document = read_published_json(outputs, _descriptor(publication, "planning_checkpoint"))
    if document.get("format") != "cisei-planning-checkpoint" or type(document.get("version")) is not int or document["version"] != 1 or document["inputs"] != runtime_inputs:
        raise ValueError("Invalid planning checkpoint identity")
    if compiled_hash != document["compiled_sha256"]:
        return None
    for descriptor in header["files"] + header.get("requires", []):
        if descriptor["role"] not in {"feature_cache", "feature_cache_index", "planning_checkpoint"}:
            verified_published_file(outputs, descriptor)
    graph = _restore_graph(document)
    kind = document["planner"]
    if kind not in {"graph", "cell", "mesh"}:
        raise ValueError("Invalid checkpoint planner")
    options = document["candidate_options"]
    if options is not None and options["type"] not in {"tune", "build"}:
        raise ValueError("Unsupported checkpoint candidate options")
    options = (CandidateTuneBody if options["type"] == "tune" else CandidateEdgeBuildBody)(**options["values"]) if options is not None else None
    if options is None and kind != "mesh":
        raise ValueError("Checkpoint candidate options are missing")
    if options is not None and options.planner != kind:
        raise ValueError("Checkpoint candidate planner mismatch")
    state = ExecutionState(**document["execution"]) if document["execution"] is not None else None
    if state is not None:
        state.metric_reuse_summary = document.get('metric_reuse')
        if state.metric_reuse_summary is not None:
            summary = state.metric_reuse_summary
            if (not isinstance(summary,dict) or set(summary) != {'reused_construction','evaluated'}
                    or any(type(v) is not int or v < 0 for v in summary.values())):
                raise ValueError('Invalid saved metric reuse summary')
        if type(state.metrics_ready) is not bool or not isinstance(state.metric_requests, list) or state.metrics_ready and len(graph.edge_metrics) != len(graph.candidate_edges):
            raise ValueError("Checkpoint metric readiness is invalid")
        if (state.metrics_ready or state.solution_hash is not None) and not state.metric_requests:
            raise ValueError("Checkpoint execution has no completed metric request history")
        if state.solution_hash is not None and not state.metrics_ready:
            raise ValueError("Solved checkpoint has incomplete metric readiness")
        for request in state.metric_requests:
            if type(request.get("supplied_metrics")) is not bool:
                raise ValueError("Invalid saved metric request history")
            MetricComputeBody.model_validate({key: value for key, value in request.items() if key != "supplied_metrics"})
        if state.solution_hash is not None and (not isinstance(state.solution_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", state.solution_hash)):
            raise ValueError("Invalid saved solution identity")
        if state.solution_hash is not None:
            result = read_published_json(outputs, _descriptor(publication, "result"))
            if result["project_run"]["inputs"] != runtime_inputs or result["project_run"]["parameter_hash"] != state.solution_hash or graph.rpl is None:
                raise ValueError("Checkpoint result does not match execution")
    from .execution import metric_progress
    pruned = document["mesh"].get("pruned", False) if kind == "mesh" else False
    if type(pruned) is not bool:
        raise ValueError("Invalid Mesh pruning state")
    paused = kind == "mesh" and read_published_json(outputs, _descriptor(publication, "mesh_preparation"))["mesh_network"].get("expansion_status") == "paused"
    if document["boundary"] != _boundary(options, state, pruned=pruned, paused=paused) or document["batch"] != (metric_progress(state, len(graph.candidate_edges)) if state else None):
        raise ValueError("Checkpoint stage/progress disagrees with its actual prerequisites")
    cell = mesh = None
    if kind == "cell":
        cell = CellPlanner(graph, primary_tech=document["cell"]["primary_tech"])
        cell.sector_rotation_by_site = document["cell"]["rotations"]
    if kind == "mesh":
        settings = document["mesh"]
        report = read_published_json(outputs, _descriptor(publication, "mesh_preparation"))
        mesh = restore_mesh_preparation(store, identity, runtime_inputs, base_scenario, settings["options"], report)
        if type(settings["candidates_built"]) is not bool:
            raise ValueError("Invalid Mesh candidate readiness")
        if options is not None and not settings["candidates_built"]:
            raise ValueError("Mesh execution checkpoint has no built candidates")
        sites = set(graph.scenario.site_nodes)
        if not mesh.original_sites <= sites or not sites <= mesh.original_sites | mesh.selected_poles:
            raise ValueError("Mesh checkpoint changes required sites or invents repeaters")
        if not mesh.required <= {node.node_id for node in graph.rpl_nodes}:
            raise ValueError("Mesh checkpoint removes required interfaces")
        mesh.graph, mesh.candidates_built = graph, settings["candidates_built"]
        mesh.pruned = pruned
        mesh.batch_state = settings.get("batch")
        if mesh.batch_state is not None:
            from cisei_lib.planners.mesh.options import MeshNetworkOptions
            batch = mesh.batch_state
            if (not isinstance(batch, dict) or not isinstance(batch.get("retry_configs"), list)
                    or type(batch.get("profile_index")) is not int
                    or not 0 <= batch["profile_index"] <= len(batch["retry_configs"])
                    or type(batch.get("rounds_completed")) is not int or batch["rounds_completed"] < 0):
                raise ValueError("Invalid saved Mesh retry position")
            for controls in [batch["base"], *batch["retry_configs"]]:
                if set(controls) - MeshNetworkOptions.model_fields.keys():
                    raise ValueError("Unknown saved Mesh retry parameter")
                MeshNetworkOptions.model_validate(controls, context={"partial": True})
            MeshNetworkOptions(segment_threshold=batch["final_threshold"])
        if settings.get("final_threshold") is not None:
            from cisei_lib.planners.mesh.options import MeshNetworkOptions
            mesh.final_threshold = MeshNetworkOptions(segment_threshold=settings["final_threshold"]).segment_threshold
        if state is not None and state.solution_hash is not None:
            network = mesh.to_result_dict()["mesh_network"]
            saved_network = report["mesh_network"]
            if any(network[key] != saved_network[key] for key in
                   ("phase", "selected_repeaters", "used_repeaters", "removed_repeaters", "unserved_interfaces")):
                raise ValueError("Saved Mesh result disagrees with its solution checkpoint")
            from .execution import mesh_execution_parameters
            if result["project_run"]["parameters"].get("mesh") != mesh_execution_parameters(mesh):
                raise ValueError("Saved Mesh provenance disagrees with its expansion/phase")
    if state is not None and state.solution_hash is not None:
        from cisei_lib.project_io.project_operations import _locked_inputs
        with _locked_inputs(store, identity) as (_, _, current):
            if current != runtime_inputs:
                raise ValueError("Inputs changed during checkpoint restoration")
            restore_published_file(outputs, _descriptor(publication, "result"))
    return {"graph": graph, "options": options, "state": state, "cell": cell, "mesh": mesh}


def graph_checkpoint(graph):
    """Serialize current graph records for checkpoints and saved link proposals."""
    config = graph.scenario.to_json_dict()
    config.pop("instances", None)
    config.pop("overrides", None)
    config.setdefault("net", {})["candidate_edges"] = []
    return {
        "scenario": config,
        "candidates": [{"src": a, "dst": b, "attrs": GraphPlanner._json_value(graph._edge_attrs(a, b))}
                       for a, b in graph.candidate_edges],
        "candidates_built": graph._candidates_built,
        "metrics": [{"src": a, "dst": b, "metric": cost} for (a, b), cost in graph.edge_metrics.items()],
        "solution": _solution_graph(graph)}


def mesh_report(mesh):
    """Expose the latest accepted network even before final candidate solving."""
    report = mesh.to_result_dict()
    latest = report if mesh.graph.rpl is not None else mesh.iterations[-1]["result"]
    report["mesh_network"]["latest_network"] = {key: latest[key] for key in
        ("counts", "rpl_nodes", "planned_nodes", "planned_edges") if key in latest}
    report["mesh_network"]["batch"] = getattr(mesh, "batch_state", None)
    report["mesh_network"]["final_solve_threshold"] = getattr(mesh, "final_threshold", mesh.hard_limit or mesh.threshold)
    return report
