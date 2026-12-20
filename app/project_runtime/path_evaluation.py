"""Evaluate solved preferred paths through existing server metric routines."""
from collections import Counter
from statistics import fmean, quantiles

from cisei_lib.planners import GraphPlanner
from cisei_lib.planners.shared.input_values import is_blank
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.planning_results import load_planning_result, save_planning_result
from .planning_checkpoints import project_equipment


def optimize_parents(runtime, store, identity, *, path_metric, network_metric):
    """Preview a preferred tree without changing the solved planner or checkpoint."""
    state = runtime.planning_runs[identity['project_id']]
    saved = load_planning_result(store, identity, parameter_hash=state.solution_hash, planner='mesh')
    if not saved['valid']:
        return saved
    result = saved['result']
    equipment = project_equipment(runtime, OperationOutputs(store, identity))
    report = GraphPlanner.optimize_saved_parents(
        result, equipment, path_metric=path_metric, network_metric=network_metric, include_details=True)
    optimized = report.pop('result')
    report['network_evaluation'] = _evaluation(
        optimized, equipment, optimized['path_details'], path_metric, network_metric,
        report['optimized']['network_score'])
    # Keep the large preparation and raw metrics out of this read-only response.
    network = {key: optimized[key] for key in ('rpl_nodes', 'planned_nodes', 'planned_edges')}
    return {'valid': True, 'stage': 'mesh_parent_optimization', 'issues': [],
            'parameter_hash': state.solution_hash, 'path_metric': path_metric,
            'network_metric': network_metric, 'network': network, **report}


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
    result = saved['result']
    evaluation = _evaluation(result, equipment, paths, path_metric, network_metric, network_score)
    result.update(path_metric=path_metric, path_scores=scores, path_details=paths,
                  path_origins=list(scores), network_evaluation=evaluation)
    save_planning_result(store, identity, runtime.active_project, result)
    return {'valid': True, 'stage': f'{planner_kind}_path_evaluation', 'issues': [],
            **runtime.active_project, 'parameter_hash': state.solution_hash,
            'path_metric': path_metric, 'paths': paths, 'network_evaluation': evaluation}


def _evaluation(result, equipment, paths, path_metric, network_metric, network_score):
    """Use the scored segments' aggregate loads, counting each link once per route."""
    parents = {row['node_id']: row['parent'] for row in result['planned_nodes']}
    devices, demand = Counter(), Counter()
    for item in equipment or ():
        device = item['device_id']
        devices[device] += 1
        units = item.get('traffic_units')
        demand[device] += 1.0 if is_blank(units) else float(units)

    links, path_rows = {}, []
    for path in paths:
        origin = node = path['node_id']
        route = []
        for segment in path['segments']:
            parent = parents[node]
            if node not in links:
                load = sum(item['carga'] for item in segment['load'])
                cost = segment['segment_metric']
                links[node] = dict(source=node, destination=parent, load=load, cost=cost,
                                   weighted_load=load * cost, crossing=0, limited=0)
            link = links[node]
            link['crossing'] += 1
            route.append(link)
            node = parent
        peak = max((link['weighted_load'] for link in route), default=0.0)
        # Show the first maximum from the origin. Count every tied bottleneck.
        limiting = [link for link in route if link['weighted_load'] == peak]
        for link in limiting:
            link['limited'] += 1
        first = limiting[0] if limiting else {}
        device = path['device_id']
        path_rows.append(dict(node_id=origin, devices=devices[device], local_load=demand[device],
            bottleneck=(f"{first['source']} → {first['destination']}" if first else None),
            load=first.get('load'), cost=first.get('cost'), weighted_load=peak, score=path['score'],
            route=[{k: link[k] for k in ('source', 'destination', 'load', 'cost', 'weighted_load')}
                   for link in route]))
    link_rows = sorted(links.values(), key=lambda row: -row['weighted_load'])
    path_rows.sort(key=lambda row: -row['score'])
    scores = {row['node_id']: row['score'] for row in paths}
    values = list(scores.values())
    if not values:
        return dict(path_metric=path_metric, network_metric=network_metric, path_scores={},
                    path_rows=[], link_rows=[], network_score=None,
                    summary=dict(path_count=0, average_score=None,
                                 worst_path=dict(node_id=None, score=None), quantiles={}))
    cuts = quantiles(values, n=100, method='inclusive') if len(values) > 1 else [values[0]] * 99
    worst = max(sorted(scores), key=scores.__getitem__)
    return {'path_metric': path_metric, 'network_metric': network_metric,
        'path_scores': scores, 'path_rows': path_rows, 'link_rows': link_rows, 'network_score': network_score,
        'summary': {'path_count': len(values), 'average_score': fmean(values),
                    'worst_path': {'node_id': worst, 'score': scores[worst]},
                    'quantiles': {f'p{p}': cuts[p-1] for p in (50, 90, 95)}}}
