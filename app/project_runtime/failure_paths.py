"""Read-only link contingency analysis of a saved interface parent DAG."""
from collections import Counter

import networkx as nx

from cisei_lib.planners import GraphPlanner
from cisei_lib.planners.shared import metric_compiler as mc
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.planning_results import load_planning_result
from .path_evaluation import _evaluation
from .planning_checkpoints import project_equipment


def paths_with_failures(runtime, store, identity, *, planner_kind, **options):
    state = runtime.planning_runs[identity['project_id']]
    saved = load_planning_result(store, identity, parameter_hash=state.solution_hash, planner=planner_kind)
    if not saved['valid']:
        return saved
    equipment = project_equipment(runtime, OperationOutputs(store, identity))
    return {'valid': True, 'issues': [], 'stage': f'{planner_kind}_paths_with_failures',
            **runtime.active_project, 'parameter_hash': state.solution_hash,
            **evaluate_failures(saved['result'], equipment, **options)}


def _surviving_tree(result, failed_links, *, retained=None, blocked=()):
    if retained is None:
        retained, _ = GraphPlanner._saved_parent_graph(result)
    graph = retained.copy()
    failed = set()
    for a, b in failed_links:
        if not (graph.has_edge(a, b) or graph.has_edge(b, a)):
            raise ValueError(f'Link is not a retained parent link: {a} ↔ {b}')
        failed.add(tuple(sorted((a, b))))

    # Edges point upstream. Resolve the entire parent route before its children.
    rows = {row['node_id']: row for row in result['planned_nodes']}
    reachable = set()
    for node in reversed(list(nx.topological_sort(graph))):
        if node in blocked:
            continue
        row = rows[node]
        if row.get('connected') and row['parent'] is None:
            reachable.add(node)
            continue
        for parent in [row['parent'], *row.get('alternate_parents', [])]:
            if parent in reachable and tuple(sorted((node, parent))) not in failed:
                graph.nodes[node]['parent'] = parent
                reachable.add(node)
                break
    return graph.subgraph(reachable), sorted(failed)


def _routes(rows, paths):
    parents = {row['node_id']: row['parent'] for row in rows}
    routes = {}
    for path in paths:
        route = [path['node_id']]
        for _ in path['segments']:
            route.append(parents[route[-1]])
        routes[path['device_id']] = route
    return routes


def evaluate_failures(result, equipment, *, failed_links, path_metric, network_metric):
    graph, failed = _surviving_tree(result, failed_links)
    path_score = mc.compile_path_metric_spec(GraphPlanner._metric_spec_text(path_metric))
    network_score = mc.compile_network_metric_spec(GraphPlanner._metric_spec_text(network_metric))
    paths, loads = GraphPlanner._score_tree(graph, equipment or None, path_score)
    score = network_score(tuple(path['score'] for path in paths), loads) if paths else None
    surviving = [{'node_id': node, 'parent': data['parent']} for node, data in graph.nodes(data=True)]
    evaluation = _evaluation({'planned_nodes': surviving}, equipment, paths, path_metric, network_metric, score)
    original, _ = _surviving_tree(result, [])
    original_paths, _ = GraphPlanner._score_tree(original, equipment or None, path_score)
    before = _routes(result['planned_nodes'], original_paths)
    after = _routes(surviving, paths)
    # Projects without an attachment inventory report communication devices.
    endpoints = equipment or [{'device_id': device} for device in sorted({
        row['device_id'] for row in result.get('rpl_nodes') or result['planned_nodes']})]
    impacts = []
    for item in endpoints:
        device = item['device_id']
        old, new = before.get(device, []), after.get(device, [])
        if not old:
            status = 'previously unserved'
        elif not new:
            status = 'disconnected'
        else:
            status = 'unchanged' if old == new else 'rerouted'
        impacts.append(dict(device_id=device, equipment_id=item.get('equipment_id'),
                            status=status, original_path=old, surviving_path=new))
    return dict(failed_links=failed, path_metric=path_metric, network_metric=network_metric,
                paths=paths, network_evaluation=evaluation, impacts=impacts,
                impact_counts=dict(Counter(item['status'] for item in impacts)))
