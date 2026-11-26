"""Previous /planning scenario API; retained for original SDK workflows."""
from __future__ import annotations
import asyncio
import hashlib
import json
import uuid
from time import monotonic
from typing import Any
from fastapi import APIRouter, Query, Request
from app.feature_cache import FeatureCache, CachedGeo
from cisei_lib.planners import CellPlanner, GraphPlanner

from app.planning_support import (
    PlannerKind,
    MeshLinkBody,
    MeshNetworkBody,
    MeshExpansionBody,
    prepare_mesh_repeaters,
    ScenarioBody,
    DefineScenarioBody,
    ScenarioConfigurationBody,
    CandidateEdgeBuildBody,
    CandidateTuneBody,
    MetricComputeBody,
    SolveBody,
    ResultEvaluateBody,
    WorkflowRunBody,
    prepare_candidate_edges,
    PathScoreBody,
    NetworkScoreBody,
    SavedParentOptimizationBody,
    _mesh_planners,
    _build_candidate_edge_planner,
    _compute_or_assign_metrics,
    _candidate_response,
    _metrics_response,
    _solution_response,
    _evaluation_response,
    _evaluation_payload,
    _solution_from_result,
    _scenario_from_dict,
    _stored_scenario,
    _stored_planner,
    _geo_base_url,
    _scenario_summary,
    _table_records,
    _ok,
    _error,
)

router = APIRouter(prefix="/planning", tags=["planning"])


@router.post('/scenarios/{scenario_id}/mesh/path_options')
def mesh_path_options(request: Request, scenario_id: str, body: MeshExpansionBody):
    try:
        from cisei_lib.planners.mesh.mesh_planner import MeshPlanner
        scenario = _stored_scenario(request, scenario_id)
        engine = MeshPlanner(scenario, geo=None, **body.model_dump(exclude={
            'geo_base_url', 'checkpoint', 'max_rounds', 'path_source', 'path_parent',
            'retry_unserved'}))
        if not body.path_source:
            return _ok(engine.path_study_inputs(body.checkpoint))
        _, served, parents = engine.path_study_inputs(body.checkpoint, body.path_source)
        return _ok([dict(id=n.node_id, rank=served[n.node_id]['rank']) for n in parents])
    except Exception as exc:
        return _error(exc)


@router.post('/scenarios/{scenario_id}/mesh/plan_network')
async def plan_mesh_network(request: Request, scenario_id: str, body: MeshNetworkBody):
    """Construct a mesh without modifying the stored input scenario."""
    try:
        from cisei_lib.planners.mesh.mesh_planner import MeshPlanner
        runtime = request.app.state.runtime
        scenario = _stored_scenario(request, scenario_id)
        cache = runtime.feature_caches.setdefault(scenario_id, FeatureCache())
        geo = CachedGeo(runtime, cache, base_url=_geo_base_url(body.geo_base_url),
                        user_prefix='mesh-network', pool_size=2, timeout=120.0)
        options = body.model_dump(exclude={'geo_base_url'})
        planner = MeshPlanner(scenario, geo=geo, **options)
        graph, result = await planner.plan()
        runtime.planning_planners[scenario_id] = graph
        _mesh_planners(runtime)[scenario_id] = planner
        return _ok(result)
    except Exception as exc:
        return _error(exc)


@router.post('/scenarios/{scenario_id}/mesh/add_repeaters')
async def add_mesh_repeaters(request: Request, scenario_id: str, body: MeshNetworkBody):
    """Run only repeater addition; common stages follow explicitly."""
    try:
        result = await prepare_mesh_repeaters(request.app.state.runtime, scenario_id, body,
                                             run_id=request.headers.get('X-Mesh-Run-ID'))
        return _ok(result)
    except Exception as exc:
        return _error(exc)


@router.get('/scenarios/{scenario_id}/mesh/add_repeaters/progress')
async def mesh_repeater_progress(request: Request, scenario_id: str):
    """Return a small read-only snapshot for the current repeater run."""
    state = request.app.state.runtime.mesh_progress.get(scenario_id)
    run_id = request.headers.get('X-Mesh-Run-ID')
    if state is None or (run_id and state['run_id'] != run_id):
        return _ok(dict(status='waiting'))
    now = monotonic()
    end = now if state['status'] == 'running' else state['updated']
    public = {key: value for key, value in state.items()
              if key not in {'started', 'updated', 'run_id', 'result', 'task',
                             'path_engine', 'path_scenario', 'path_proposal', 'path_baseline_graph'}}
    return _ok(dict(public, elapsed_s=end-state['started'],
                    last_update_s=now-state['updated']))


@router.post('/scenarios/{scenario_id}/mesh/expansions', status_code=202)
async def start_mesh_expansion(request: Request, scenario_id: str, body: MeshExpansionBody):
    """Schedule a finite batch and acknowledge it before any RF work."""
    try:
        runtime = request.app.state.runtime
        scenario = _stored_scenario(request, scenario_id)
        geo_url = _geo_base_url(body.geo_base_url)
        baseline_graph = runtime.planning_planners.get(scenario_id)
        previous = runtime.mesh_progress.get(scenario_id)
        if previous and previous['status'] == 'running':
            raise RuntimeError('Repeater addition is already running for this scenario')
        run_id = uuid.uuid4().hex
        now = monotonic()
        state = dict(run_id=run_id, status='running', stage='preparing', started=now, updated=now)
        runtime.mesh_progress[scenario_id] = state

        def progress(update):
            state.update(update, updated=monotonic())

        def prepare(geo):
            from cisei_lib.planners.mesh.mesh_planner import MeshPlanner
            options = body.model_dump(exclude={'geo_base_url', 'max_rounds', 'checkpoint',
                                               'path_source', 'path_parent', 'retry_unserved'})
            scenario_config = scenario.to_json_dict()
            scenario_fingerprint = hashlib.sha256(json.dumps(
                scenario_config, sort_keys=True, separators=(',', ':'), allow_nan=False
            ).encode()).hexdigest()
            fingerprint = hashlib.sha256(json.dumps(
                [scenario_config, options, geo_url], sort_keys=True,
                separators=(',', ':'), allow_nan=False).encode()).hexdigest()
            checkpoint = body.checkpoint
            if body.path_source is not None:
                return MeshPlanner(scenario, geo=geo, **options), fingerprint
            engine = MeshPlanner(scenario, geo=geo, **options)
            engine.expansion_scenario_fingerprint = scenario_fingerprint
            if body.retry_unserved and checkpoint is None:
                raise ValueError('retry_unserved requires a saved expansion checkpoint')
            if checkpoint is not None:
                changed = checkpoint.get('expansion_fingerprint') != fingerprint
                saved_scenario = checkpoint.get('expansion_scenario_fingerprint')
                if (checkpoint.get('expansion_status') not in {'paused', 'complete', 'stalled'}
                        or saved_scenario not in (None, scenario_fingerprint)
                        or (changed and not body.retry_unserved)):
                    raise ValueError('Saved expansion does not match the current inputs; use resume=False to start again')
                engine.restore_expansion(checkpoint)
                if changed:
                    engine.tried.clear()
            return engine, fingerprint

        async def run():
            try:
                geo = CachedGeo(runtime, runtime.feature_caches.setdefault(scenario_id, FeatureCache()),
                                base_url=geo_url, user_prefix='mesh-network', pool_size=2, timeout=120.0)
                engine, fingerprint = await asyncio.to_thread(prepare, geo)
                if body.path_source is not None:
                    step, proposed = await engine.improve_path(
                        body.checkpoint, body.path_source, body.path_parent)
                    state.update(path_engine=engine, path_scenario=scenario, path_proposal=proposed,
                                 path_baseline_graph=baseline_graph)
                    progress(dict(status='complete', result=dict(
                        run_id=run_id, step=dict(step, applied=False, selected_destination=None),
                        can_apply=proposed is not None)))
                    return
                engine.expansion_fingerprint = fingerprint
                result = await engine.add_repeaters(progress=progress, max_rounds=body.max_rounds)
                if _stored_scenario(request, scenario_id) is not scenario:
                    raise RuntimeError('Scenario changed during expansion; reopen the project')
                _mesh_planners(runtime)[scenario_id] = engine
                runtime.planning_planners[scenario_id] = engine.graph
                progress(dict(status='complete', result=result))
            except Exception as exc:
                progress(dict(status='failed', error=str(exc)))
            finally:
                if state['status'] == 'running':
                    progress(dict(status='cancelled'))

        state['task'] = asyncio.create_task(run())
        return _ok(dict(run_id=run_id))
    except Exception as exc:
        return _error(exc)


@router.post('/scenarios/{scenario_id}/mesh/expansions/{run_id}/apply_path')
async def apply_mesh_path(request: Request, scenario_id: str, run_id: str):
    try:
        runtime = request.app.state.runtime
        state = runtime.mesh_progress.get(scenario_id, {})
        if (state.get('run_id') != run_id or state.get('path_proposal') is None
                or state.get('path_scenario') is not _stored_scenario(request, scenario_id)):
            raise ValueError('No applicable path proposal for this scenario')
        engine = state['path_engine']
        current = runtime.planning_planners.get(scenario_id)
        if current is not state['path_baseline_graph'] and current is not engine.graph:
            raise ValueError('The network changed after this proposal was started')
        _mesh_planners(runtime)[scenario_id] = engine
        runtime.planning_planners[scenario_id] = engine.graph
        return _ok(state['path_proposal'])
    except Exception as exc:
        return _error(exc)


@router.get('/scenarios/{scenario_id}/mesh/expansions/{run_id}')
async def get_mesh_expansion(request: Request, scenario_id: str, run_id: str):
    state = request.app.state.runtime.mesh_progress.get(scenario_id)
    if state is None or state['run_id'] != run_id:
        return _error(RuntimeError('Expansion job is no longer available on this worker'))
    response = await mesh_repeater_progress(request, scenario_id)
    if state['status'] == 'complete':
        if 'mesh_network' in state['result']:
            response['data']['expansion_status'] = state['result']['mesh_network']['expansion_status']
        if request.query_params.get('result') == 'true':
            response['data']['result'] = state['result']
    return response


@router.post('/scenarios/{scenario_id}/mesh/load_expansion')
def load_mesh_expansion(request: Request, scenario_id: str, report: dict[str, Any]):
    try:
        from cisei_lib.planners.mesh.mesh_planner import MeshPlanner
        runtime = request.app.state.runtime
        if runtime.mesh_progress.get(scenario_id, {}).get('status') == 'running':
            raise ValueError('Wait for the current mesh study to finish')
        engine = MeshPlanner(
            _stored_scenario(request, scenario_id), geo=None,
            parent_candidates=report['parent_candidates'], corridor_m=report['corridor_m'],
            final_degree=report['final_degree'], segment_threshold=report['segment_threshold'],
            assume_symmetric_features=report.get('assume_symmetric_features', False))
        result = engine.load_expanded_network(report)
        _mesh_planners(runtime)[scenario_id] = engine
        runtime.planning_planners[scenario_id] = engine.graph
        return _ok(result)
    except Exception as exc:
        return _error(exc)


@router.post('/scenarios/{scenario_id}/mesh/remove_unused_repeaters')
def remove_mesh_repeaters(request: Request, scenario_id: str):
    """Remove optional radios unused by required terminal paths, after solve."""
    try:
        runtime = request.app.state.runtime
        engine = _mesh_planners(runtime).get(scenario_id)
        if engine is None:
            raise ValueError('Call add_repeaters before removing unused repeaters')
        engine.graph = _stored_planner(request, scenario_id)
        result = engine.remove_unused_repeaters()
        runtime.planning_planners[scenario_id] = engine.graph
        return _ok(result)
    except Exception as exc:
        return _error(exc)


@router.post('/scenarios/{scenario_id}/mesh/plan_link')
async def plan_mesh_link(request: Request, scenario_id: str, body: MeshLinkBody):
    """Search available sites for repeaters; save an independent link solution.

    The original scenario remains unchanged. Only selected sites receive
    proposed equipment in the result. No legacy home directories are accessed.
    """
    try:
        from cisei_lib.planners.mesh.mesh_link_planner import MeshLinkPlanner
        runtime = request.app.state.runtime
        scenario = _stored_scenario(request, scenario_id)
        cache = runtime.feature_caches.setdefault(scenario_id, FeatureCache())
        geo = CachedGeo(runtime, cache, base_url=_geo_base_url(body.geo_base_url),
                        user_prefix='mesh', pool_size=2, timeout=120.0)
        planner = MeshLinkPlanner(scenario, src_site=body.src_site, dst_site=body.dst_site,
                                  pole_sites=body.pole_sites, poles=body.poles, geo=geo,
                                  max_repeaters=body.max_repeaters,
                                  max_candidates=body.max_candidates,
                                  segment_threshold=body.segment_threshold,
                                  search_heuristic=body.search_heuristic,
                                  search_midpoint=body.search_midpoint,
                                  assume_symmetric_features=body.assume_symmetric_features)
        graph, result = await planner.plan()
        runtime.planning_planners[scenario_id] = graph
        _mesh_planners(runtime).pop(scenario_id, None)
        return _ok(result)
    except Exception as exc:
        return _error(exc)


@router.get("/status", summary="Planning runtime status")
def status(request: Request):
    runtime = request.app.state.runtime
    return _ok(
        {
            "scenarios": len(runtime.planning_scenarios),
            "planners": len(runtime.planning_planners),
            "geo_pools": runtime.geo_pool_status(),
        }
    )


@router.post(
    "/scenarios/define",
    summary="Stage 1 - define a planning scenario",
)
def define_scenario(request: Request, body: DefineScenarioBody):
    try:
        scenario = _scenario_from_dict(body.scenario)
        scenario_id = body.scenario_id or uuid.uuid4().hex

        runtime = request.app.state.runtime
        runtime.planning_scenarios[scenario_id] = scenario
        runtime.planning_planners.pop(scenario_id, None)
        _mesh_planners(runtime).pop(scenario_id, None)
        if hasattr(runtime, "feature_caches"):
            runtime.feature_caches.pop(scenario_id, None)

        return _ok(
            {
                "scenario_id": scenario_id,
                "planner": body.planner,
                "summary": _scenario_summary(scenario),
                "validation_errors": scenario.validate(),
                "scenario": scenario.to_json_dict(include_sites=True),
            }
        )
    except Exception as exc:
        return _error(exc)


@router.post("/scenarios/{scenario_id}/configuration")
def upload_configuration(request: Request, scenario_id: str, body: ScenarioConfigurationBody):
    """Merge local overrides, validate, then clear all computed scenario state.

    Antenna models merge by library id; profiles by profile id; metrics by tech.
    Nothing is written to the shared server resource files. Rebuild candidates
    and recompute metrics after a successful update.
    """
    try:
        config = _stored_scenario(request, scenario_id).to_config_dict(include_sites=True)
        if body.antenna_library is not None:
            from cisei_lib.planners.shared.antenna_planner import antenna_models_from_config
            antenna_models_from_config(body.antenna_library)
            models = {item["id"]: item for item in config.get("antenna_library", {}).get("antennas", [])}
            models.update({item["id"]: item for item in body.antenna_library["antennas"]})
            config["antenna_library"] = {"antennas": list(models.values())}
        for profile_id, overrides in body.antennas.items():
            config.setdefault("antennas", {}).setdefault(profile_id, {}).update(overrides)
        config.setdefault("metrics", {}).update(body.metrics)
        scenario = _scenario_from_dict(config)
        # Validate and compile before replacing any live scenario state.
        planner = GraphPlanner(scenario)
        for antenna in scenario.antenna_profiles.values():
            if antenna.model_id is not None:
                planner.antenna_planner.model(antenna.model_id)
        runtime = request.app.state.runtime
        runtime.planning_scenarios[scenario_id] = scenario
        runtime.planning_planners.pop(scenario_id, None)
        _mesh_planners(runtime).pop(scenario_id, None)
        return _ok({
            "scenario_id": scenario_id,
            "summary": _scenario_summary(scenario),
            "validation_errors": [],
            "scenario": scenario.to_json_dict(include_sites=True),
            "requires_rebuild": True,
        })
    except Exception as exc:
        return _error(exc)


@router.post("/scenarios/{scenario_id}/features/cache")
def import_feature_cache(request: Request, scenario_id: str, body: dict[str, Any]):
    try:
        _stored_scenario(request, scenario_id)
        cache = FeatureCache.from_document(body)
        request.app.state.runtime.feature_caches[scenario_id] = cache
        return _ok({"entries": len(cache.records), "revision": cache.revision})
    except Exception as exc:
        return _error(exc)


@router.get("/scenarios/{scenario_id}/features/cache")
def export_feature_cache(
    request: Request,
    scenario_id: str,
    if_revision: str | None = None,
    after: str | None = None,
):
    try:
        _stored_scenario(request, scenario_id)
        caches = request.app.state.runtime.feature_caches
        cache = caches.get(scenario_id)
        if cache is None:
            cache = caches.setdefault(scenario_id, FeatureCache())
        document, revision, partial = cache.export_since(cursor=after, if_revision=if_revision)
        return {**_ok(document), "revision": revision, "partial": partial}
    except Exception as exc:
        return _error(exc)


@router.get(
    "/scenarios",
    summary="Stage 1 - list defined scenarios",
)
def list_scenarios(request: Request):
    runtime = request.app.state.runtime
    return _ok(
        [
            {
                "scenario_id": scenario_id,
                "summary": _scenario_summary(scenario),
                "has_candidate_edges": scenario_id in runtime.planning_planners,
            }
            for scenario_id, scenario in runtime.planning_scenarios.items()
        ]
    )


@router.get(
    "/scenarios/{scenario_id}",
    summary="Stage 1 - inspect a defined scenario",
)
def get_scenario(request: Request, scenario_id: str):
    try:
        scenario = _stored_scenario(request, scenario_id)
        return _ok(
            {
                "scenario_id": scenario_id,
                "summary": _scenario_summary(scenario),
                "validation_errors": scenario.validate(),
                "scenario": scenario.to_json_dict(include_sites=True),
            }
        )
    except Exception as exc:
        return _error(exc)


@router.delete(
    "/scenarios/{scenario_id}",
    summary="Stage 1 - delete a defined scenario",
)
def delete_scenario(request: Request, scenario_id: str):
    runtime = request.app.state.runtime
    removed = scenario_id in runtime.planning_scenarios
    runtime.planning_scenarios.pop(scenario_id, None)
    runtime.planning_planners.pop(scenario_id, None)
    _mesh_planners(runtime).pop(scenario_id, None)
    if hasattr(runtime, "feature_caches"):
        runtime.feature_caches.pop(scenario_id, None)
    return _ok({"scenario_id": scenario_id, "removed": removed})


@router.post(
    "/scenarios/validate",
    summary="Stage 1 - validate a scenario without storing it",
)
def validate_scenario(body: ScenarioBody):
    try:
        scenario = _scenario_from_dict(body.scenario)
        return _ok(
            {
                "summary": _scenario_summary(scenario),
                "validation_errors": scenario.validate(),
            }
        )
    except Exception as exc:
        return _error(exc)


@router.post(
    "/scenarios/{scenario_id}/candidate_edges/build",
    summary="Stage 2 - build candidate edges",
)
def build_candidate_edges(
    request: Request,
    scenario_id: str,
    body: CandidateEdgeBuildBody,
):
    try:
        return prepare_candidate_edges(request.app.state.runtime, scenario_id, body)
    except Exception as exc:
        return _error(exc)


@router.get(
    "/scenarios/{scenario_id}/candidate_edges",
    summary="Stage 2 - inspect built candidate edges",
)
def get_candidate_edges(
    request: Request,
    scenario_id: str,
):
    try:
        planner = _stored_planner(request, scenario_id)
        body = CandidateEdgeBuildBody(planner="graph")
        return _candidate_response(planner, body)
    except Exception as exc:
        return _error(exc)


@router.post(
    "/scenarios/{scenario_id}/candidate_edges/tune",
    summary="Stage 3 - tune candidate edges before metric computation",
)
def tune_candidates(
    request: Request,
    scenario_id: str,
    body: CandidateTuneBody,
):
    try:
        if body.planner != "cell":
            raise ValueError("Candidate tuning is currently implemented for planner='cell'")

        scenario = _stored_scenario(request, scenario_id)
        cell = CellPlanner(scenario, primary_tech=body.primary_tech)
        cell.build_primary_candidates(
            sector_aware=body.sector_aware,
            limit_m=body.limit_m,
            degree=body.degree,
        )
        tuning = cell.tune_sectors(
            site_ids=body.site_ids,
            apply_rotation=body.apply_rotation,
            prune_empty=body.prune_empty,
            step_deg=body.step_deg,
            uncovered_weight=body.uncovered_weight,
            imbalance_weight=body.imbalance_weight,
            sector_aware=body.sector_aware,
            limit_m=body.limit_m,
            degree=body.degree,
        )

        request.app.state.runtime.planning_planners[scenario_id] = cell.graph
        return _ok(
            {
                "candidate_edges": tuning["candidate_edges"],
                "rotation": _table_records(tuning["rotation"]),
                "prune": _table_records(tuning["prune"]),
                "sectors": _table_records(tuning["sectors"]),
            }
        )
    except Exception as exc:
        return _error(exc)


@router.post(
    "/scenarios/{scenario_id}/metrics/compute",
    summary="Stage 4/5 - extract features and compute link metrics",
)
async def compute_metrics(
    request: Request,
    scenario_id: str,
    body: MetricComputeBody,
):
    try:
        planner = _stored_planner(request, scenario_id)
        runtime = request.app.state.runtime
        if body.assume_symmetric_features is None:
            engine = _mesh_planners(runtime).get(scenario_id)
            body = body.model_copy(update={'assume_symmetric_features':
                bool(engine and engine.assume_symmetric_features)})
        await _compute_or_assign_metrics(
            planner,
            body,
            runtime=request.app.state.runtime,
            cache=request.app.state.runtime.feature_caches.setdefault(scenario_id, FeatureCache()),
        )
        response = _metrics_response(planner, include_features=body.include_features)
        if body.batch_size is not None:
            total = len(planner.candidate_edges)
            response["data"]["batch"] = {
                "offset": body.batch_offset,
                "next_offset": min(body.batch_offset + body.batch_size, total),
                "total_links": total,
                "complete": body.batch_offset + body.batch_size >= total,
            }
        return response
    except Exception as exc:
        return _error(exc)


@router.get(
    "/scenarios/{scenario_id}/metrics",
    summary="Stage 5 - inspect computed link metrics",
)
def get_metrics(
    request: Request,
    scenario_id: str,
    include_features: bool = False,
):
    try:
        planner = _stored_planner(request, scenario_id)
        return _metrics_response(planner, include_features=include_features)
    except Exception as exc:
        return _error(exc)


@router.post(
    "/scenarios/{scenario_id}/solution/solve",
    summary="Stage 6 - solve the network",
)
def solve_network(request: Request, scenario_id: str, body: SolveBody | None = None):
    try:
        planner = _stored_planner(request, scenario_id)
        if any(edge not in planner.edge_metrics for edge in planner.candidate_edges):
            raise RuntimeError("Metrics are incomplete. Finish all batches before solving.")
        options = body or SolveBody()
        planner.run_rpl(max_edge_metric=options.max_edge_metric, parent_set_size=options.parent_set_size)
        return _solution_response(planner)
    except Exception as exc:
        return _error(exc)


@router.get(
    "/scenarios/{scenario_id}/solution",
    summary="Stage 6 - inspect solved network",
)
def get_solution(request: Request, scenario_id: str):
    try:
        planner = _stored_planner(request, scenario_id)
        return _solution_response(planner)
    except Exception as exc:
        return _error(exc)


@router.get(
    "/scenarios/{scenario_id}/evaluation",
    summary="Stage 7 - evaluate planning result",
)
def evaluate_result(
    request: Request,
    scenario_id: str,
    rank_threshold: float = Query(..., ge=0),
    primary_tech: str = "lte",
    solution_kind: PlannerKind = "graph",
):
    try:
        planner = _stored_planner(request, scenario_id)
        return _evaluation_response(
            planner,
            rank_threshold=rank_threshold,
            primary_tech=primary_tech,
            solution_kind=solution_kind,
        )
    except Exception as exc:
        return _error(exc)


@router.post(
    "/results/evaluate",
    summary="Stage 7 - evaluate a serialized planning result",
)
def evaluate_serialized_result(body: ResultEvaluateBody):
    try:
        solution = _solution_from_result(
            body.result,
            solution_kind=body.solution_kind,
        )
        return _ok(
            solution.evaluation_payload(
                rank_threshold=body.rank_threshold,
                primary_tech=body.primary_tech,
            )
        )
    except Exception as exc:
        return _error(exc)


@router.post("/results/optimize-parents")
def optimize_saved_parents(body: SavedParentOptimizationBody):
    try:
        return _ok(GraphPlanner.optimize_saved_parents(
            body.result, body.attached_equipment,
            path_metric=body.path_metric, network_metric=body.network_metric))
    except Exception as exc:
        return _error(exc)


@router.post("/results/network-metric")
def evaluate_network_metric(body: NetworkScoreBody):
    from statistics import fmean, quantiles

    try:
        scores = list(body.path_scores.values())
        network_score = GraphPlanner.network_metric(scores, metric_spec=body.metric_spec)
        worst = max(sorted(body.path_scores), key=body.path_scores.__getitem__)
        cuts = quantiles(scores, n=100, method="inclusive") if len(scores) > 1 else [scores[0]] * 99
        return _ok({
            "path_metric": body.path_metric,
            "network_metric": body.network_metric,
            "path_scores": body.path_scores,
            "network_score": network_score,
            "summary": {
                "path_count": len(scores),
                "average_score": fmean(scores),
                "worst_path": {"node_id": worst, "score": body.path_scores[worst]},
                "quantiles": {f"p{p}": cuts[p - 1] for p in (50, 90, 95)},
            },
        })
    except Exception as exc:
        return _error(exc)


@router.post("/scenarios/{scenario_id}/paths/score")
def score_paths(request: Request, scenario_id: str, body: PathScoreBody):
    try:
        planner = _stored_planner(request, scenario_id)
        rows = planner.score_paths(body.attached_equipment, metric_spec=body.metric_spec,
                                   include_all_interfaces=True)
        return _ok({row["node_id"]: row["score"] for row in rows})
    except Exception as exc:
        return _error(exc)


@router.get(
    "/scenarios/{scenario_id}/export/result",
    summary="Stage 8 - export planning result",
)
def export_result(
    request: Request,
    scenario_id: str,
    include_features: bool = False,
    rank_threshold: float | None = None,
    primary_tech: str = "lte",
    solution_kind: PlannerKind = "graph",
):
    try:
        planner = _stored_planner(request, scenario_id)
        result = planner.to_result_dict(include_features=include_features)
        mesh = _mesh_planners(request.app.state.runtime).get(scenario_id)
        if mesh is not None and mesh.repeaters_added:
            mesh.graph = planner
            result['mesh_network'] = mesh.to_result_dict(include_features=include_features)['mesh_network']
        if rank_threshold is not None:
            result["evaluation"] = _evaluation_payload(
                planner,
                rank_threshold=rank_threshold,
                primary_tech=primary_tech,
                solution_kind=solution_kind,
            )
        return _ok(result)
    except Exception as exc:
        return _error(exc)


@router.get(
    "/scenarios/{scenario_id}/export/scenario",
    summary="Stage 8 - export scenario definition",
)
def export_scenario(request: Request, scenario_id: str):
    try:
        scenario = _stored_scenario(request, scenario_id)
        return _ok(scenario.to_json_dict(include_sites=True))
    except Exception as exc:
        return _error(exc)


@router.post(
    "/workflow/run",
    summary="Shortcut - run a complete planning workflow in one request",
)
async def run_workflow(request: Request, body: WorkflowRunBody):
    try:
        scenario = _scenario_from_dict(body.scenario)
        if body.planner == 'mesh':
            if body.tune_candidates or body.edge_metrics is not None or body.batch_size is not None:
                raise ValueError('Mesh workflow requires automatic metrics without tuning or fixed-size batches')
            from cisei_lib.planners.mesh.mesh_planner import MeshPlanner
            options = (body.mesh or MeshNetworkBody()).model_dump(exclude={'geo_base_url'})
            engine = MeshPlanner(scenario, geo=None, **options)
            engine.geo = CachedGeo(request.app.state.runtime, FeatureCache(),
                                   base_url=_geo_base_url(body.geo_base_url), user_prefix='mesh-network',
                                   pool_size=body.geo_pool_size, timeout=body.geo_timeout)
            await engine.add_repeaters()
            graph = engine.build_candidate_edges(preserve_existing=body.preserve_existing)
            await graph.compute_edge_metrics(engine.geo, bidirectional=True,
                                             assume_symmetric_features=engine.assume_symmetric_features)
            if body.solve:
                graph.run_rpl(max_edge_metric=engine.threshold)
                result = engine.remove_unused_repeaters()
                graph = engine.graph
            else:
                result = graph.to_result_dict(include_features=body.include_features)
            if body.solve and body.rank_threshold is not None:
                result['evaluation'] = _evaluation_payload(graph, rank_threshold=body.rank_threshold,
                    primary_tech=body.primary_tech, solution_kind='mesh')
            return _ok(result)
        planner = _build_candidate_edge_planner(scenario, body)

        tuning_payload = None
        if body.tune_candidates:
            if body.planner != "cell":
                raise ValueError("Candidate tuning is currently implemented for planner='cell'")
            cell = CellPlanner(scenario, primary_tech=body.primary_tech)
            cell.graph = planner
            tuning = cell.tune_sectors(
                site_ids=body.site_ids,
                apply_rotation=body.apply_rotation,
                prune_empty=body.prune_empty,
                step_deg=body.step_deg,
                uncovered_weight=body.uncovered_weight,
                imbalance_weight=body.imbalance_weight,
                sector_aware=body.sector_aware,
                limit_m=body.limit_m,
                degree=body.degree,
            )
            planner = cell.graph
            tuning_payload = {
                "candidate_edges": tuning["candidate_edges"],
                "rotation": _table_records(tuning["rotation"]),
                "prune": _table_records(tuning["prune"]),
                "sectors": _table_records(tuning["sectors"]),
            }

        await _compute_or_assign_metrics(
            planner,
            body,
            runtime=request.app.state.runtime,
        )
        if body.solve:
            planner.run_rpl()

        result = planner.to_result_dict(include_features=body.include_features)
        if tuning_payload is not None:
            result["candidate_tuning"] = tuning_payload
        if body.rank_threshold is not None and body.solve:
            result["evaluation"] = _evaluation_payload(
                planner,
                rank_threshold=body.rank_threshold,
                primary_tech=body.primary_tech,
                solution_kind=body.planner,
            )
        return _ok(result)
    except Exception as exc:
        return _error(exc)
