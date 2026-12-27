"""Shared planning request models and execution helpers. No HTTP routes.

Both project runtime adapters and the previous scenario API use these existing
implementations; importing project support does not register legacy endpoints.
"""
from __future__ import annotations
import os
from time import monotonic
from collections.abc import Mapping
from typing import Any, Literal
from fastapi import Request
from pydantic import BaseModel, Field
from app.feature_cache import FeatureCache, CachedGeo
from cisei_lib.planners.mesh.options import MeshLinkOptions, MeshNetworkOptions
from cisei_lib.project_io.placements import effective_placements
from cisei_lib.planners import (
    CellPlanningSolution,
    CellPlanner,
    GraphPlanner,
    PlanningScenario,
    PlanningSolution,
)
import cisei_lib.planners.shared.planner_reports as reports

PlannerKind = Literal["graph", "cell", "mesh"]


class MeshLinkBody(MeshLinkOptions):
    """Single-link pole search using the scenario's equipment profiles."""
    src_site: str
    dst_site: str
    pole_sites: list[str] | None = None
    poles: list[dict[str, Any]] | None = None
    geo_base_url: str | None = None


class MeshNetworkBody(MeshNetworkOptions):
    """Progressive network construction with a shared pool of optional poles."""
    poles: list[dict[str, Any]] = Field(default_factory=list)
    geo_base_url: str | None = None


class MeshExpansionBody(MeshNetworkBody):
    max_rounds: int = Field(default=1, ge=1)
    checkpoint: dict[str, Any] | None = None
    retry_unserved: bool = False
    path_source: str | None = None
    path_parent: str | None = None


async def prepare_mesh_repeaters(runtime, scenario_id, body, *, run_id=None):
    """Shared operation for legacy bodies and server-prepared project inputs."""
    from cisei_lib.planners.mesh.mesh_planner import MeshPlanner
    scenario = runtime.planning_scenarios[scenario_id]
    previous = runtime.mesh_progress.get(scenario_id)
    if previous and previous['status'] == 'running':
        raise RuntimeError('Repeater addition is already running for this scenario')
    now = monotonic()
    state = dict(run_id=run_id, status='running', stage='preparing', started=now, updated=now)
    runtime.mesh_progress[scenario_id] = state

    def progress(update):
        state.update(update, updated=monotonic())

    try:
        geo = CachedGeo(runtime, runtime.feature_caches.setdefault(scenario_id, FeatureCache()),
                        base_url=_geo_base_url(body.geo_base_url), user_prefix='mesh-network',
                        pool_size=2, timeout=120.0)
        engine = MeshPlanner(scenario, geo=geo, **body.model_dump(exclude={'geo_base_url'}))
        result = await engine.add_repeaters(progress=progress)
        _mesh_planners(runtime)[scenario_id] = engine
        runtime.planning_planners[scenario_id] = engine.graph
        if hasattr(runtime, 'candidate_options'):
            runtime.candidate_options.pop(scenario_id, None)
        if hasattr(runtime, 'planning_runs'):
            runtime.planning_runs.pop(scenario_id, None)
        progress(dict(status='complete'))
        return result
    except Exception as exc:
        state.update(status='failed', error=str(exc), updated=monotonic())
        raise
    finally:
        if state['status'] == 'running':
            state.update(status='cancelled', updated=monotonic())


class ScenarioBody(BaseModel):
    """A complete PlanningScenario configuration as JSON."""

    scenario: dict[str, Any] = Field(default_factory=dict)


class DefineScenarioBody(ScenarioBody):
    """Define or replace a stored planning scenario."""

    scenario_id: str | None = None
    planner: PlannerKind = 'graph'


class ScenarioConfigurationBody(BaseModel):
    """Scenario-local library, antenna profile and metric overrides."""

    antenna_library: dict[str, Any] | None = None
    antennas: dict[str, dict[str, Any]] = Field(default_factory=dict)
    metrics: dict[str, str | dict[str, Any]] = Field(default_factory=dict)


class CandidateEdgeBuildBody(BaseModel):
    """
    Build the candidate-edge graph, without feature extraction.

    ``planner="graph"`` uses generic connectivity rules from the scenario.
    ``planner="cell"`` uses direct cell-to-client candidate construction,
    optionally applying sector geometry.
    """

    planner: PlannerKind = "graph"
    preserve_existing: bool = True
    primary_tech: str = "lte"
    sector_aware: bool = True
    limit_m: float | None = None
    degree: int | None = None


class CandidateTuneBody(CandidateEdgeBuildBody):
    """
    Tune/review candidates before costly feature extraction.

    Currently implemented for ``planner="cell"``. It can suggest sector
    rotation and optionally apply rotation/prune empty sectors.
    """

    site_ids: list[str] | None = None
    apply_rotation: bool = False
    prune_empty: bool = False
    step_deg: float = 5.0
    uncovered_weight: float = 10.0
    imbalance_weight: float = 1.0


class MetricComputeBody(BaseModel):
    """
    Compute or provide edge metrics for the built candidate graph.

    If ``edge_metrics`` is supplied, no feature service call is made. Otherwise
    the planner uses ``AsyncGeoServicePool`` to call the external features
    service and then collapses features into per-tech metrics.
    """

    edge_metrics: list[dict[str, Any]] | None = None
    batch_offset: int = Field(default=0, ge=0)
    batch_size: int | None = Field(default=None, ge=1)
    include_features: bool = False
    geo_base_url: str | None = None
    geo_user_prefix: str = "planning-api"
    geo_pool_size: int = 1
    geo_timeout: float = 120.0
    bidirectional: bool = False
    assume_symmetric_features: bool | None = None


class SolveBody(BaseModel):
    """Optional per-edge eligibility limit; omitted preserves existing behavior."""
    max_edge_metric: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    parent_set_size: int = Field(default=1, ge=1, strict=True)


class ResultEvaluateBody(BaseModel):
    """
    Evaluate a serialized planning result without runtime scenario state.

    ``result`` must be a dictionary previously exported by
    ``/planning/scenarios/{scenario_id}/export/result`` or an equivalent
    ``GraphPlanner.to_result_dict`` payload.
    """

    result: dict[str, Any] = Field(default_factory=dict)
    rank_threshold: float = Field(..., ge=0)
    primary_tech: str = "lte"
    solution_kind: PlannerKind = "graph"


class WorkflowRunBody(
    ScenarioBody,
    CandidateTuneBody,
    MetricComputeBody,
):
    """
    One-shot workflow for MCP or simple notebook calls.

    It executes the staged sequence in memory:
    define scenario -> build candidate edges -> optional tune candidates ->
    compute/provide metrics -> solve network -> evaluate/export result.
    """

    mesh: MeshNetworkBody | None = None
    tune_candidates: bool = False
    solve: bool = True
    rank_threshold: float | None = None


def prepare_candidate_edges(runtime, scenario_id, body):
    """Shared runtime operation for legacy and saved-project API adapters.

    Generate candidates using existing planner implementations, then publish
    the planner. No feature extraction or local-file interpretation occurs.
    """
    scenario = runtime.planning_scenarios[scenario_id]
    if body.planner == 'mesh':
        engine = _mesh_planners(runtime).get(scenario_id)
        if engine is None:
            raise ValueError('Call add_repeaters before building mesh candidates')
        planner = engine.build_candidate_edges(preserve_existing=body.preserve_existing)
    elif body.planner == 'cell':
        cell = getattr(runtime, "cell_planners", {}).get(scenario_id)
        if cell is None or cell.primary_tech != body.primary_tech:
            cell = CellPlanner(scenario, primary_tech=body.primary_tech)
        cell.build_primary_candidates(sector_aware=body.sector_aware, limit_m=body.limit_m, degree=body.degree)
        planner = cell.graph
    else:
        planner = _build_candidate_edge_planner(scenario, body)
    response = _candidate_response(planner, body)
    runtime.planning_planners[scenario_id] = planner
    if hasattr(runtime, "cell_planners"):
        if body.planner == 'cell':
            runtime.cell_planners[scenario_id] = cell
        else:
            runtime.cell_planners.pop(scenario_id, None)
    if hasattr(runtime, "candidate_options"):
        runtime.candidate_options[scenario_id] = body
    if hasattr(runtime, "planning_runs"):
        runtime.planning_runs.pop(scenario_id, None)
    if body.planner != 'mesh':
        _mesh_planners(runtime).pop(scenario_id, None)
    return response


class PathScoreBody(BaseModel):
    metric_spec: str
    attached_equipment: list[dict[str, Any]] | None = None


class NetworkScoreBody(BaseModel):
    path_metric: str
    network_metric: str = "default_network"
    metric_spec: str = "default_network"
    path_scores: dict[str, float]


class SavedParentOptimizationBody(BaseModel):
    result: dict[str, Any]
    attached_equipment: list[dict[str, Any]] | None = None
    path_metric: str
    network_metric: str


def _mesh_planners(runtime):
    # Preserve compatibility with lightweight runtimes used by API clients/tests.
    if not hasattr(runtime, 'mesh_planners'):
        runtime.mesh_planners = {}
    return runtime.mesh_planners


def _build_candidate_edge_planner(
    scenario: PlanningScenario,
    body: CandidateEdgeBuildBody,
) -> GraphPlanner:
    if body.planner == "graph":
        planner = GraphPlanner(scenario)
        planner.build_candidate_edges_from_rules(
            preserve_existing=body.preserve_existing,
        )
        return planner

    if body.planner == "cell":
        cell = CellPlanner(scenario, primary_tech=body.primary_tech)
        cell.build_primary_candidates(
            sector_aware=body.sector_aware,
            limit_m=body.limit_m,
            degree=body.degree,
        )
        return cell.graph

    raise ValueError(f"Unsupported planner: {body.planner}")


def metric_geo(runtime, cache, body):
    return CachedGeo(
        runtime, cache if cache is not None else FeatureCache(),
        cache_name=getattr(body, "feature_cache_name", None),
        feature_group=getattr(body, "feature_group", "full"),
        base_url=_geo_base_url(body.geo_base_url),
        user_prefix=body.geo_user_prefix,
        pool_size=body.geo_pool_size,
        timeout=body.geo_timeout,
    )


async def _compute_or_assign_metrics(
    planner: GraphPlanner,
    body: MetricComputeBody,
    *,
    runtime=None,
    cache=None,
    reusable_metrics=None,
) -> dict | None:
    if body.edge_metrics is not None:
        planner._sync_interfaces()
        metrics = _edge_metric_mapping(body.edge_metrics)
        planner._validate_active_edges(metrics)
        planner.edge_metrics = metrics
        return

    if runtime is None:
        raise RuntimeError(
            "Reusable runtime is required when edge_metrics are not supplied"
        )

    geo = metric_geo(runtime, cache, body)
    if reusable_metrics is not None:
        if body.batch_size is None or body.batch_offset == 0:
            planner.edge_metrics = {}
            planner.edge_features = {}
        edges = (planner.candidate_edges if body.batch_size is None else
                 planner.candidate_edges[body.batch_offset:body.batch_offset + body.batch_size])
        reused = {edge:reusable_metrics[edge] for edge in edges if edge in reusable_metrics}
        missing = [edge for edge in edges if edge not in reused]
        await planner.compute_edge_metrics(geo, missing, manage_geo=False, accumulate=True,
            bidirectional=body.bidirectional, assume_symmetric_features=bool(body.assume_symmetric_features))
        for edge, saved in reused.items():
            planner.edge_metrics[edge] = saved['metric']
            planner.edge_features[edge] = {'metric_origin':'mesh_construction',
                'construction_metric_identity':saved['identity'],
                'features_direction':saved.get('features_direction')}
        return {'reused_construction':len(reused), 'evaluated':len(missing)}
    if body.batch_size is None:
        await planner.compute_edge_metrics(geo, manage_geo=False, bidirectional=body.bidirectional,
                                           assume_symmetric_features=bool(body.assume_symmetric_features))
    else:
        if body.batch_offset == 0:
            planner.edge_metrics = {}
            planner.edge_features = {}
            planner.rpl = None
        edges = planner.candidate_edges[body.batch_offset:body.batch_offset + body.batch_size]
        await planner.compute_edge_metrics(geo, edges, manage_geo=False, accumulate=True,
                                           bidirectional=body.bidirectional,
                                           assume_symmetric_features=bool(body.assume_symmetric_features))


def _candidate_response(
    planner: GraphPlanner,
    body: CandidateEdgeBuildBody,
):
    payload = {
        "counts": planner.to_result_dict(
            include_metrics=False,
            include_features=False,
        )["counts"],
        "candidate_edges": _table_records(reports.edge_table(planner, "candidate")),
    }
    payload["diagnostics"] = {
        "stage": "candidate_generation",
        "issues": ([] if planner.candidate_edges else [{
            "code": "no_candidate_links",
            "severity": "warning",
            "message": "No candidate links are available after candidate generation. Review interface activation, compatibility, explicit links and connectivity rules.",
        }]),
    }
    if body.planner == "cell":
        cell = CellPlanner(planner, primary_tech=body.primary_tech)
        payload["sectors"] = _table_records(cell.sector_candidate_table())
    if body.planner in {"graph", "cell"}:
        payload["rpl_nodes"] = planner._rpl_node_records(planner.rpl_nodes)
        payload["antenna_placements"] = effective_placements(planner.scenario)
    return _ok(payload)


def _metrics_response(
    planner: GraphPlanner,
    *,
    include_features: bool,
):
    payload = {
        "counts": planner.to_result_dict(
            include_features=include_features,
        )["counts"],
        "metrics": _table_records(reports.edge_table(planner, "metric")),
    }
    if include_features:
        payload["features"] = planner.to_result_dict(
            include_features=True,
        ).get("edge_features", [])
    return _ok(payload)


def _solution_response(planner: GraphPlanner):
    if planner.rpl is None:
        raise RuntimeError("No saved solution. Compute link metrics and run solve() before inspecting the solution.")
    result = planner.to_result_dict(
        include_candidates=False,
        include_metrics=False,
        include_features=False,
    )
    return _ok(
        {
            "counts": result["counts"],
            "planned_nodes": result["planned_nodes"],
            "planned_edges": result["planned_edges"],
        }
    )


def _evaluation_response(
    planner: GraphPlanner,
    *,
    rank_threshold: float,
    primary_tech: str,
    solution_kind: PlannerKind = "graph",
):
    return _ok(
        _evaluation_payload(
            planner,
            rank_threshold=rank_threshold,
            primary_tech=primary_tech,
            solution_kind=solution_kind,
        )
    )


def _evaluation_payload(
    planner: GraphPlanner,
    *,
    rank_threshold: float,
    primary_tech: str,
    solution_kind: PlannerKind = "graph",
) -> dict[str, Any]:
    if planner.rpl is None:
        raise RuntimeError("No saved solution. Compute link metrics and run solve() before evaluating the network.")
    result = planner.to_result_dict(
        include_candidates=True,
        include_metrics=True,
        include_features=False,
    )
    solution = _solution_from_result(result, solution_kind=solution_kind)
    return solution.evaluation_payload(
        rank_threshold=rank_threshold,
        primary_tech=primary_tech,
    )


def _solution_from_result(
    result: Mapping[str, Any],
    *,
    solution_kind: PlannerKind,
) -> PlanningSolution:
    if solution_kind == "cell":
        return CellPlanningSolution.from_result(result)
    return PlanningSolution.from_result(result)


def _scenario_from_dict(config: Mapping[str, Any]) -> PlanningScenario:
    return PlanningScenario.from_config_dict(config)


def _stored_scenario(request: Request, scenario_id: str) -> PlanningScenario:
    runtime = request.app.state.runtime
    try:
        return runtime.planning_scenarios[scenario_id]
    except KeyError as exc:
        raise KeyError(f"Unknown planning scenario: {scenario_id}") from exc


def _stored_planner(request: Request, scenario_id: str) -> GraphPlanner:
    runtime = request.app.state.runtime
    try:
        return runtime.planning_planners[scenario_id]
    except KeyError as exc:
        raise KeyError(
            f"No prepared planner for scenario: {scenario_id}. "
            "Run the candidate_edges/build stage first."
        ) from exc


def _edge_metric_mapping(
    records: list[dict[str, Any]],
) -> dict[tuple[str, str], float]:
    metrics = {}
    for record in records:
        src = str(record["src"])
        dst = str(record["dst"])
        metrics[(src, dst)] = float(record["metric"])
    return metrics


def _geo_base_url(value: str | None) -> str:
    base_url = (
        value
        or os.getenv("PLANNING_FEATURES_BASE_URL")
        or os.getenv("FEATURES_SERVICE_URL")
        or os.getenv("GEO_BASE_URL")
    )
    if not base_url:
        raise RuntimeError(
            "geo_base_url is required when edge_metrics are not supplied. "
            "Set request.geo_base_url or PLANNING_FEATURES_BASE_URL."
        )
    return base_url


def _scenario_summary(scenario: PlanningScenario) -> dict[str, Any]:
    return {
        "working_crs": scenario.working_crs,
        "antennas": len(scenario.antenna_profiles),
        "interfaces": len(scenario.interface_profiles),
        "devices": len(scenario.device_profiles),
        "sites": len(scenario.site_nodes),
        "connectivity_rules": len(scenario.connectivity_rules),
        "manual_candidate_edges": len(scenario.candidate_edges),
        "metrics": sorted(scenario.metric_specs_by_tech),
    }


def _table_records(table) -> list[dict[str, Any]]:
    if hasattr(table, "to_dict"):
        records = table.to_dict(orient="records")
    else:
        records = list(table)

    return [_json_value(record) for record in records]


def _ok(data: Any, *, kind: str = "json") -> dict[str, Any]:
    return {"status": "OK", "kind": kind, "data": _json_value(data)}


def _error(exc: Exception) -> dict[str, Any]:
    return {"status": "error", "kind": "text", "data": str(exc)}


def _json_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if value != value or value in {float("inf"), float("-inf")}:
            return None
        return value
    if hasattr(value, "item"):
        return _json_value(value.item())
    if hasattr(value, "tolist"):
        return _json_value(value.tolist())
    return str(value)
