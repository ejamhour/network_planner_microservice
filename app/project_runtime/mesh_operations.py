"""Latest-state Mesh batch/retry and redesign orchestration, independent of UI.

Inputs are validated controls plus the server's accepted network. Existing
MeshPlanner methods perform search; this module prepares continuation, saves
separate proposal records and reconstructs their already-computed application.
No caller supplies a historical iteration or executable Python object.
"""
from copy import copy, deepcopy

from app.feature_cache import CachedGeo, FeatureCache
from app.planning_support import _geo_base_url
from cisei_lib.planners import MeshPlanner, PlanningScenario
from cisei_lib.project_io.mesh_inputs import prepare_mesh_inputs
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.output_files import read_published_json, write_json_output
from cisei_lib.project_io.mesh_state import pending_state, PROPOSAL_POINTER, MeshStateConflict
from .execution import _fingerprint
from .planning_checkpoints import mesh_report, graph_checkpoint, _restore_graph
from starlette.concurrency import run_in_threadpool


def latest_baseline(mesh):
    """Move the legacy panel's latest-solution selection onto the server."""
    report = mesh_report(mesh)
    network = deepcopy(report["mesh_network"])
    if mesh.graph.rpl is not None:
        snapshot = {"scenario": mesh.graph.scenario.to_config_dict(include_sites=True),
                    "result": {key: value for key, value in report.items() if key != "mesh_network"}}
        snapshot["scenario"]["net"] = {"candidate_edges": report["planned_edges"]}
        network["iterations"] = [*network["iterations"][:-1], snapshot]
    return network


def new_engine(runtime, store, identity, options, geo_url, *, search=True):
    controls = prepare_mesh_inputs(store, identity, runtime.planning_scenarios[identity["project_id"]],
                                   runtime.active_project, options)
    geo = CachedGeo(runtime, runtime.feature_caches.setdefault(identity["project_id"], FeatureCache()),
        base_url=_geo_base_url(geo_url), user_prefix="mesh-network", pool_size=2, timeout=120.0) if search else None
    return MeshPlanner(runtime.planning_scenarios[identity["project_id"]], geo=geo, **controls)


async def run_batch(runtime, store, identity, body, progress):
    """Continue bounded node studies; retry profiles share one round budget."""
    project_id = identity["project_id"]
    previous = runtime.mesh_planners.get(project_id)
    saved = getattr(previous, "batch_state", None) or {}
    base = {**saved.get("base", {}), **body.options}
    retries = saved.get("retry_configs", []) if body.retry_configs is None else body.retry_configs
    changed = bool(saved and (base != saved.get("base") or retries != saved.get("retry_configs")))
    index = 0 if changed else saved.get("profile_index", 0)
    profiles = [base, *[{**base, **overrides} for overrides in retries]]
    index = min(index, len(profiles) - 1)
    baseline = latest_baseline(previous) if previous is not None else None
    engine = await run_in_threadpool(new_engine, runtime, store, identity, profiles[index], body.geo_base_url)
    final_threshold = engine.hard_limit or base.get("segment_threshold", saved.get("final_threshold", engine.threshold))
    if baseline is not None:
        engine.restore_expansion(baseline)
        if changed:
            engine.tried.clear()
    start = len(engine.steps)
    initial = start
    while True:
        engine.expansion_fingerprint = _fingerprint([engine.scenario.to_json_dict(), profiles[index]])
        engine.expansion_scenario_fingerprint = _fingerprint(engine.scenario.to_json_dict())
        remaining = None if body.max_rounds is None else body.max_rounds - (len(engine.steps) - start)
        if remaining is not None and remaining <= 0:
            break
        progress({"stage": "expanding", "retry_profile": index})
        def update(values):
            progress({**values, "status": "running", "retry_profile": index})
        first_step = len(engine.steps)
        report = await engine.add_repeaters(progress=update, max_rounds=remaining, defer_fallback=True)
        effective = {key: value for key, value in engine.request_options.items() if key != "poles"}
        for step in engine.steps[first_step:]:
            step.update(retry_profile=index, effective_options=effective)
        report = mesh_report(engine)
        if engine.expansion_status is None:
            served = {row["node_id"] for row in engine.iterations[-1]["result"]["planned_nodes"]}
            engine.expansion_status = "stalled" if engine.required - served else "complete"
            report = mesh_report(engine)
        network = report["mesh_network"]
        if body.max_rounds is not None and len(engine.steps) - start >= body.max_rounds and engine.expansion_status == "stalled" and index < len(profiles) - 1:
            engine.expansion_status = "paused"
            break
        if engine.expansion_status != "stalled" or index == len(profiles) - 1:
            break
        index += 1
        next_engine = await run_in_threadpool(new_engine, runtime, store, identity, profiles[index], body.geo_base_url)
        next_engine.restore_expansion(network)
        next_engine.tried.clear()
        engine = next_engine
    if engine.expansion_status != "paused" and engine.hard_limit is not None:
        # Only after all configured target searches: accept saved usable paths.
        # This phase performs no new feature requests and consumes no search rounds.
        searched_steps = len(engine.steps)
        fallback_engine = await run_in_threadpool(new_engine, runtime, store, identity,
                                                  profiles[index], body.geo_base_url)
        fallback_engine.restore_expansion(latest_baseline(engine))
        fallback_engine.expansion_fingerprint = engine.expansion_fingerprint
        fallback_engine.expansion_scenario_fingerprint = engine.expansion_scenario_fingerprint
        fallback_engine.tried.clear()
        await fallback_engine.add_repeaters(fallback_only=True)
        engine = fallback_engine
        engine.expansion_status = ("stalled" if engine.required - {
            row["node_id"] for row in engine.iterations[-1]["result"]["planned_nodes"]} else "complete")
    else:
        searched_steps = len(engine.steps)
    engine.batch_state = {"base": base, "retry_configs": retries, "profile_index": index,
                          "final_threshold": final_threshold,
                          "rounds_completed": searched_steps - initial}
    engine.final_threshold = final_threshold
    # Preserve final accepted state when this call performed no study at all.
    if previous is not None and len(engine.steps) == initial:
        batch_state = engine.batch_state
        engine = copy(previous)
        engine.batch_state = batch_state
        engine.final_threshold = final_threshold
        runtime.mesh_planners[project_id] = engine
    else:
        runtime.mesh_planners[project_id] = engine
        runtime.planning_planners[project_id] = engine.graph
        runtime.candidate_options.pop(project_id, None)
        runtime.planning_runs.pop(project_id, None)
    report = mesh_report(engine)
    warnings = []
    if report["mesh_network"]["quality"]["needs_improvement"]:
        warnings.append({"code": "mesh_quality_target_unmet", "severity": "warning",
                         "message": "Fallback connections were retained within the explicit hard limit; review segments above the quality target."})
    if any(edge["metric"] > final_threshold for edge in engine.iterations[-1]["result"]["planned_edges"]):
        warnings.append({"code": "retry_solve_threshold", "severity": "warning",
                         "message": "Review the final solve eligibility threshold for links accepted by retry profiles."})
    return {"valid": True, "stage": "mesh_batch", "issues": warnings, **runtime.active_project,
            "expansion_status": engine.expansion_status, "rounds_completed": engine.batch_state["rounds_completed"],
            "effective_options": {key: value for key, value in engine.request_options.items() if key != "poles"}, "result": report}


async def create_proposal(runtime, store, identity, body, proposal_id):
    """Save a computed link separately; do not replace the accepted engine."""
    current = runtime.mesh_planners.get(identity["project_id"])
    if current is None or not current.iterations:
        raise MeshStateConflict("mesh_expansion_required", "Complete a Mesh batch before requesting a link redesign.")
    baseline = latest_baseline(current)
    options = {**{k: v for k, v in current.request_options.items() if k != "poles"}, **body.options}
    engine = await run_in_threadpool(new_engine, runtime, store, identity, options, body.geo_base_url)
    step, proposed = await engine.improve_path(baseline, body.node_id, body.parent_id)
    state = "awaiting_decision" if proposed is not None else "unavailable"
    artifact = f"outputs/mesh/proposals/{proposal_id}/proposal.json"
    pointer = {"state": state, "proposal_id": proposal_id, "artifact": artifact,
               "originating_operation_id": proposal_id, "decision_operation_id": None}
    document = {"format": "mesh-link-proposal", "version": 1, "proposal_id": proposal_id,
        "input_hash": runtime.active_project["input_hash"], "node_id": body.node_id,
        "parent_id": body.parent_id, "effective_options": options,
        "step": {**step, "applied": False, "selected_destination": None},
        "final_threshold": engine.hard_limit or getattr(current, "final_threshold", current.threshold),
        "batch": deepcopy(getattr(current, "batch_state", None)),
        "candidate": None if proposed is None else {"report": proposed, "graph": graph_checkpoint(engine.graph)}}
    outputs = OperationOutputs(store, identity)
    write_json_output(outputs.destination(artifact), document)
    write_json_output(outputs.destination(PROPOSAL_POINTER), pointer)
    report = {"valid": True, "stage": "mesh_proposal", "issues": [], **runtime.active_project,
              "proposal_id": proposal_id, "proposal_state": state, "can_apply": proposed is not None,
              "node_id": body.node_id, "parent_id": body.parent_id, "effective_options": options}
    if proposed is None:
        report["issues"] = [{"code": "no_feasible_link", "severity": "warning",
                             "message": "The search produced no applicable link; planning is not blocked."}]
    return report, pointer, [(artifact, "mesh_proposal", "application/json"),
                             (PROPOSAL_POINTER, "mesh_proposal_state", "application/json")]


def proposal_artifacts(outputs, publication):
    return [item for item in publication["outputs"]["files"] + publication["outputs"].get("requires", [])
            if item["role"] in {"mesh_proposal", "mesh_proposal_state"}]


def load_proposal(store, identity):
    outputs = OperationOutputs(store, identity)
    publication = outputs.checkpoint("mesh_proposal")
    if publication is None:
        return {"state": "none", "proposal_id": None}, []
    state = pending_state(store, identity)
    artifacts = [item for item in proposal_artifacts(outputs, publication)
                 if item["role"] == "mesh_proposal_state" or item["path"] == state.get("artifact")]
    return state, artifacts


def restore_proposal_engine(runtime, store, identity, proposal_id):
    outputs = OperationOutputs(store, identity)
    state, artifacts = load_proposal(store, identity)
    if state["state"] != "awaiting_decision" or state["proposal_id"] != proposal_id:
        raise MeshStateConflict("proposal_not_pending", "This link is not the pending proposal.")
    descriptor = next(item for item in artifacts if item["role"] == "mesh_proposal")
    document = read_published_json(outputs, descriptor)
    if document["input_hash"] != runtime.active_project["input_hash"] or document["proposal_id"] != proposal_id:
        raise ValueError("Saved proposal does not match project inputs")
    engine = new_engine(runtime, store, identity, document["effective_options"], None, search=False)
    validate_proposal_document(document, runtime.active_project["input_hash"])
    network = document["candidate"]["report"]["mesh_network"]
    engine.restore_expansion(network)
    engine.expanded_scenario = PlanningScenario.from_config_dict(network["expanded_scenario"])
    engine.expansion_status = network.get("expansion_status")
    engine.expansion_fingerprint = network.get("expansion_fingerprint")
    engine.expansion_scenario_fingerprint = network.get("expansion_scenario_fingerprint")
    engine.repeaters_added = engine.expansion_status != "paused"
    engine.graph = _restore_graph(document["candidate"]["graph"])
    engine.candidates_built = False
    engine.pruned = False
    engine.final_threshold = document["final_threshold"]
    engine.batch_state = document.get("batch")
    sites = set(engine.graph.scenario.site_nodes)
    if (not engine.original_sites <= sites or not sites <= engine.original_sites | engine.selected_poles
            or not engine.selected_poles <= engine.poles.keys()
            or not engine.required <= {node.node_id for node in engine.graph.rpl_nodes}):
        raise ValueError("Proposal changes required sites or invents infrastructure")
    return engine, descriptor


def validate_proposal_document(document, input_hash):
    """Shared restore/apply syntax and graph validation; never execute search."""
    from uuid import UUID
    if document["format"] != "mesh-link-proposal" or document["version"] != 1 or document["input_hash"] != input_hash:
        raise ValueError("Invalid saved link proposal identity")
    if UUID(document["proposal_id"]).hex != document["proposal_id"]:
        raise ValueError("Invalid proposal identifier")
    from cisei_lib.planners.mesh.options import MeshNetworkOptions
    MeshNetworkOptions(segment_threshold=document["final_threshold"])
    if (document["step"]["source"] != document["node_id"]
            or document["step"]["attempts"][0]["destination"] != document["parent_id"]):
        raise ValueError("Proposal endpoints disagree with the computed study")
    if document["candidate"] is not None:
        graph = _restore_graph(document["candidate"]["graph"])
        result = document["candidate"]["report"]
        search = document["step"]["attempts"][0]["result"]["mesh_search"]
        if search["src_interface"] != document["node_id"] or search["dst_interface"] != document["parent_id"]:
            raise ValueError("Proposal search identity mismatch")
        if any(graph.to_result_dict()[key] != result[key] for key in ("planned_nodes", "planned_edges")):
            raise ValueError("Proposal result and computed graph disagree")
