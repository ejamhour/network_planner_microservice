"""Network execution state and orchestration over existing server implementations.

No HTTP routing or local SDK behavior lives here. Candidates are prepared by the
existing GraphPlanner; metrics and solve use its existing methods. This adapter
tracks stage readiness and result provenance, not another planning algorithm.
"""
from dataclasses import dataclass, field
from hashlib import sha256
import json
from math import isfinite

from app.feature_cache import FeatureCache
from app.planning_support import _compute_or_assign_metrics, _metrics_response, _table_records
from cisei_lib.project_io.placements import effective_placements
from cisei_lib.planners.cell.cell_planning_solution import CellPlanningSolution
from cisei_lib.project_io.planning_results import load_planning_result, save_planning_result
from cisei_lib.project_io.diagnostics import ProjectIssue, ProjectValidationError


@dataclass
class ExecutionState:
    metric_requests: list = field(default_factory=list)
    metrics_ready: bool = False
    solution_hash: str | None = None
    metric_reuse_summary: dict | None = None


def _fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def metric_progress(state, total):
    """Expose the next bounded batch from completed request history."""
    if not state.metric_requests:
        return None
    last = state.metric_requests[-1]
    if last["supplied_metrics"] or last.get("batch_size") is None:
        return None
    return {"offset": min(last["batch_offset"], total),
            "next_offset": min(last["batch_offset"] + last["batch_size"], total),
            "total_links": total, "complete": state.metrics_ready}


async def compute_metrics(runtime, project_id, body):
    planner = runtime.planning_planners[project_id]
    state = runtime.planning_runs.setdefault(project_id, ExecutionState())
    if body.batch_offset > 0 and state.metric_requests:
        previous_group = state.metric_requests[-1].get("feature_group", "full")
        if previous_group != body.feature_group:
            raise ValueError("Changing feature_group requires restarting at batch_offset=0.")
        previous_name = state.metric_requests[-1].get("feature_cache_name") or "default"
        requested_name = body.feature_cache_name or "default"
        if requested_name != previous_name:
            raise ValueError("Changing feature_cache_name requires restarting at batch_offset=0.")
    mesh = runtime.mesh_planners.get(project_id)
    if mesh is not None and planner.rpl is not None:
        # Recalculation invalidates costs/solution readiness, not the accepted
        # topology used by the next redesign or expansion.
        from .mesh_operations import latest_baseline
        mesh.iterations = latest_baseline(mesh)["iterations"]
    planner.rpl = None
    state.solution_hash = None
    state.metrics_ready = False
    if getattr(body, 'complete_static_metrics', False) and body.edge_metrics is None:
        raise ValueError('Provide the fixed edge metrics to complete.')
    if body.edge_metrics is not None:
        # Validate supplied costs before assignment; do not allow phantom links.
        supplied = []
        candidates = {frozenset(edge): edge for edge in planner.candidate_edges}
        seen = set()
        for record in body.edge_metrics:
            src, dst, cost = str(record["src"]), str(record["dst"]), float(record["metric"])
            key = frozenset((src, dst))
            if key not in candidates or key in seen or not isfinite(cost) or cost < 0:
                raise ValueError("Each supplied metric must be a unique generated candidate with a finite nonnegative cost.")
            seen.add(key)
            a, b = candidates[key]
            supplied.append({"src": a, "dst": b, "metric": cost})
        if getattr(body, 'complete_static_metrics', False):
            for key, (src, dst) in candidates.items():
                if key in seen:
                    continue
                attrs = planner._edge_attrs(src, dst)
                if attrs.get('kind') == 'internal':
                    cost = float(attrs.get('metric', 0.0))
                else:
                    tech = attrs.get('tech')
                    formula = planner.metric_functions_by_tech.get(tech)
                    if formula is None:
                        raise ValueError(f'Missing metric for technology {tech}')
                    try:
                        cost = float(formula({}))
                    except (KeyError, ValueError) as exc:
                        raise ValueError(f'Edge {src} → {dst} requires a feature-independent metric') from exc
                if not isfinite(cost) or cost < 0:
                    raise ValueError('Static costs must be finite and nonnegative')
                supplied.append({'src': src, 'dst': dst, 'metric': cost})
        body = body.model_copy(update={"edge_metrics": supplied})
        planner.edge_features = {}
    reuse = None
    if mesh is not None and body.edge_metrics is None:
        from cisei_lib.planners.mesh.metric_reuse import reusable
        reuse = reusable(mesh, planner, body)
    reuse_summary = await _compute_or_assign_metrics(planner, body, runtime=runtime,
        cache=runtime.feature_caches.setdefault(project_id, FeatureCache()), reusable_metrics=reuse)
    if body.edge_metrics is not None or body.batch_size is None or body.batch_offset == 0:
        state.metric_requests.clear()
    state.metric_requests.append({**body.model_dump(exclude={"edge_metrics", "include_features"}),
                                  "supplied_metrics": body.edge_metrics is not None})
    state.metrics_ready = all(edge in planner.edge_metrics for edge in planner.candidate_edges)
    data = _metrics_response(planner, include_features=False)["data"]
    state.metric_reuse_summary = reuse_summary
    if reuse_summary is not None:
        data["metric_reuse"] = reuse_summary
    data["complete"] = state.metrics_ready
    if body.batch_size is not None:
        data["batch"] = metric_progress(state, len(planner.candidate_edges))
    return data


def mesh_execution_parameters(mesh):
    """Bind result reuse to expansion inputs and the retained/pruned phase."""
    return {"pruned": mesh.pruned, "selected_repeaters": sorted(mesh.selected_poles),
            "options": {key: value for key, value in mesh.request_options.items() if key != "poles"},
            "expansion_hash": _fingerprint((mesh.expanded_scenario or mesh.graph.scenario).to_json_dict())}


def solve_execution(runtime, store, identity, options, *, planner_kind, already_solved=False):
    """Reuse an exact saved execution or solve and atomically persist its result."""
    project_id = identity["project_id"]
    planner = runtime.planning_planners[project_id]
    state = runtime.planning_runs[project_id]
    if planner_kind == "mesh":
        mesh = runtime.mesh_planners[project_id]
        if mesh.hard_limit is not None and options.max_edge_metric is not None and options.max_edge_metric > mesh.hard_limit:
            raise ProjectValidationError([ProjectIssue("scenario.toml", "mesh_hard_limit_exceeded",
                "The final solve limit cannot exceed the configured Mesh hard_limit.", field="mesh.hard_limit")], stage="network_solve")
        if options.max_edge_metric is None:
            options = options.model_copy(update={"max_edge_metric": getattr(mesh, "final_threshold", mesh.hard_limit or mesh.threshold)})
    placements = effective_placements(planner.scenario)
    parameters = {
        "planner": planner_kind,
        "compiled_sha256": runtime.active_compiled_hash,
        "effective_placements_hash": _fingerprint(placements),
        "candidates": runtime.candidate_options[project_id].model_dump(),
        "candidate_hash": _fingerprint(sorted([list(edge) for edge in planner.candidate_edges])),
        "metric_hash": _fingerprint(sorted([[a, b, value] for (a, b), value in planner.edge_metrics.items()])),
        "metric_requests": state.metric_requests,
        "solve": options.model_dump(),
    }
    if planner_kind == "mesh":
        parameters["mesh"] = mesh_execution_parameters(runtime.mesh_planners[project_id])
    parameter_hash = _fingerprint(parameters)
    saved = load_planning_result(store, identity, parameter_hash=parameter_hash, planner=planner_kind)
    if {key: saved[key] for key in ("project_id", "input_hash", "input_revision")} != runtime.active_project:
        raise ProjectValidationError([ProjectIssue("result.json", "active_project_outdated",
            "Inputs changed during planning. Rebuild and activate again.")], stage=f"{planner_kind}_solve")
    reused = saved["valid"]
    if reused:
        result = saved["result"]
        if planner.rpl is None or state.solution_hash != parameter_hash:
            from cisei_lib.project_io.operation_outputs import OperationOutputs
            from .planning_checkpoints import restore_cached_solution
            restore_cached_solution(OperationOutputs(store, identity), planner, parameter_hash, result)
    else:
        if already_solved:
            if planner.rpl is None:
                raise ValueError("The supplied final graph has not been solved")
        elif planner_kind == "cell":
            runtime.cell_planners[project_id].run_rpl(**options.model_dump())
        elif planner_kind == "mesh" and mesh.protected_edges:
            planner.run_rpl(**options.model_dump(), protected_edges=mesh.protected_edges)
        else:
            planner.run_rpl(**options.model_dump())
        if planner_kind == "mesh":
            from .planning_checkpoints import mesh_report
            result = mesh_report(runtime.mesh_planners[project_id])
        else:
            result = planner.to_result_dict(include_features=False)
        result["antenna_placements"] = placements
        if planner_kind == "cell":
            cell = runtime.cell_planners[project_id]
            solution = CellPlanningSolution.from_result(result)
            result["cell"] = {
                "primary_tech": cell.primary_tech,
                "sectors": _table_records(cell.sector_candidate_table()),
                "client_service": solution.client_service_table(primary_tech=cell.primary_tech),
                "cell_load": solution.cell_load_table(primary_tech=cell.primary_tech)}
        result["project_run"] = {"planner": planner_kind, "inputs": dict(runtime.active_project),
            "parameter_hash": parameter_hash, "parameters": parameters}
    from cisei_lib.project_io.operation_outputs import OperationOutputs
    from .planning_checkpoints import project_equipment
    equipment = project_equipment(runtime, OperationOutputs(store, identity))
    if not reused or result.get("attached_equipment") != equipment:
        result["attached_equipment"] = equipment
        save_planning_result(store, identity, runtime.active_project, result)
    state.solution_hash = parameter_hash
    return {**solution_payload(result), "parameter_hash": parameter_hash,
            "saved_result": "result.json", "reused": reused}


def solution_payload(result):
    """Public solution tables plus the effective installation snapshot."""
    return {key: result[key] for key in ("counts", "planned_nodes", "planned_edges", "cell", "mesh_network", "antenna_placements", "attached_equipment")
            if key in result}
