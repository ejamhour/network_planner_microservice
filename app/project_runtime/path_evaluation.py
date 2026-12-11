"""Evaluate solved preferred paths through existing server metric routines."""
from statistics import fmean, quantiles

from cisei_lib.planners import GraphPlanner
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.planning_results import load_planning_result, save_planning_result
from .planning_checkpoints import project_equipment


def evaluate_paths(runtime, store, identity, *, planner_kind, path_metric, network_metric):
    project_id = identity['project_id']
    state = runtime.planning_runs[project_id]
    saved = load_planning_result(store, identity, parameter_hash=state.solution_hash, planner=planner_kind)
    if not saved['valid']:
        return saved
    planner = runtime.planning_planners[project_id]
    equipment = project_equipment(runtime, OperationOutputs(store, identity))
    paths = planner.score_paths(equipment if equipment else None, metric_spec=path_metric)
    scores = {row['node_id']: row['score'] for row in paths}
    if not scores:
        raise ValueError('No served equipment paths are available for evaluation.')
    values = list(scores.values())
    network_score = GraphPlanner.network_metric(values, metric_spec=network_metric)
    cuts = quantiles(values, n=100, method='inclusive') if len(values) > 1 else [values[0]] * 99
    worst = max(sorted(scores), key=scores.__getitem__)
    evaluation = {'path_metric': path_metric, 'network_metric': network_metric,
        'path_scores': scores, 'network_score': network_score,
        'summary': {'path_count': len(values), 'average_score': fmean(values),
                    'worst_path': {'node_id': worst, 'score': scores[worst]},
                    'quantiles': {f'p{p}': cuts[p-1] for p in (50, 90, 95)}}}
    result = saved['result']
    result.update(path_metric=path_metric, path_scores=scores, path_details=paths,
                  path_origins=list(scores), network_evaluation=evaluation)
    save_planning_result(store, identity, runtime.active_project, result)
    return {'valid': True, 'stage': f'{planner_kind}_path_evaluation', 'issues': [],
            **runtime.active_project, 'parameter_hash': state.solution_hash,
            'path_metric': path_metric, 'paths': paths, 'network_evaluation': evaluation}
