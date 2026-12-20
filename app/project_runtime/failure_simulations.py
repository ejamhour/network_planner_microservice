"""Independent failure sets over one immutable retained parent graph."""
from hashlib import sha256
from itertools import combinations
from collections import Counter
import json
from math import fsum

from cisei_lib.planners import GraphPlanner
from cisei_lib.planners.shared import metric_compiler as mc
from cisei_lib.planners.shared.input_values import is_blank
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.planning_results import load_planning_result
from .failure_paths import _routes, _surviving_tree
from .planning_checkpoints import project_equipment


def _inventory(result, graph):
    attrs = {frozenset((r['src'], r['dst'])): r for key in ('candidate_edges', 'metric_edges')
             for r in result.get(key, [])}
    links = []
    for i, (src, dst) in enumerate(sorted(graph.edges), 1):
        edge = attrs.get(frozenset((src, dst)), {})
        data = graph.nodes[src]['extra']
        internal = data['device_id'] == graph.nodes[dst]['extra']['device_id']
        links.append(dict(link_id=i, src=src, dst=dst, metric=graph[src][dst]['metric'],
                          kind=edge.get('kind', 'internal' if internal else 'rf'),
                          tech=edge.get('tech', data.get('tech'))))
    return links


def build_failure_scenarios(links, simultaneous_failures, include_internal):
    eligible = [(e['src'], e['dst']) for e in links if include_internal or e['kind'] != 'internal']
    if simultaneous_failures > len(eligible):
        return []
    return list(combinations(eligible, simultaneous_failures))


def _equipment(result, equipment):
    if not equipment:
        devices = sorted({r['device_id'] for r in result.get('rpl_nodes') or result['planned_nodes']})
        return [dict(device_id=d, equipment_id=d, equipment_type='device', traffic_units=0.0)
                for d in devices]
    return [dict(device_id=e['device_id'], equipment_id=e['equipment_id'],
                 equipment_type=e['equipment_type'],
                 traffic_units=1.0 if is_blank(e.get('traffic_units')) else float(e['traffic_units']))
            for e in equipment]


def _resources(result):
    return {r['node_id']: r['device_id'] for r in
            (result.get('interface_inventory') or result.get('rpl_nodes') or result['planned_nodes'])
            if r.get('enabled', True)}


def _resolve(group, resources, ids):
    if not isinstance(group, dict):
        group = {'links': group}
    interfaces = set(group.get('interfaces', []))
    devices = set(group.get('devices', []))
    missing = (interfaces - resources.keys()) | (devices - set(resources.values()))
    if missing:
        raise ValueError(f"Unknown or disabled resource: {sorted(missing)}")
    blocked = interfaces | {n for n, device in resources.items() if device in devices}
    failed = {frozenset(pair) for pair in group.get('links', [])}
    if not failed.issubset(ids):
        raise ValueError('Link is not a retained parent link')
    failed.update(pair for pair in ids if blocked.intersection(pair))
    metadata = dict(name=group.get('name', ''), description=group.get('description', ''),
                    failed_interfaces=sorted(blocked), failed_devices=sorted(devices))
    return [sorted(pair) for pair in failed], metadata


def _generate(result, links, scope, simultaneous_failures, include_internal):
    if scope == 'legacy':
        return build_failure_scenarios(links, simultaneous_failures, include_internal)
    if scope == 'links':
        groups = build_failure_scenarios(links, simultaneous_failures, include_internal)
        return [dict(name=', '.join(f'{a} → {b}' for a, b in group), links=group) for group in groups]
    resources = _resources(result)
    pool = sorted(resources if scope == 'interfaces' else set(resources.values()))
    if simultaneous_failures > len(pool):
        return []
    return [{'name': ', '.join(group), scope: group} for group in combinations(pool, simultaneous_failures)]


def _load(folder, filename):
    from cisei_lib.project_io.input_validation import _companion_path
    from cisei_lib.project_io.failure_inputs import read_failures
    import tomlkit
    folder = folder.resolve()
    files = tomlkit.parse((folder / 'scenario.toml').read_text(encoding='utf-8')).get('files', {})
    if not filename or files.get('failures') != filename:
        raise ValueError('Declare the requested TOML in [files].failures and synchronize the project')
    return read_failures(_companion_path(folder, filename))


def _scenario(index, failed, result, graph, links, ids, equipment, path_score, network_score, original):
    failed, metadata = _resolve(failed, _resources(result), ids)
    tree, failures = _surviving_tree(result, failed, retained=graph, blocked=set(metadata['failed_interfaces']))
    failed_ids = sorted(ids[frozenset(pair)] for pair in failures)
    failed_set = set(failed_ids)
    paths, segments = GraphPlanner._score_tree(tree, equipment, path_score)
    score = network_score(tuple(p['score'] for p in paths), segments) if paths else None
    parents = [dict(node_id=n, parent=data['parent']) for n, data in tree.nodes(data=True)]
    routes = _routes(parents, paths)
    scores = {p['device_id']: p['score'] for p in paths}
    loads = {e['link_id']: dict(link_id=e['link_id'], equipment_count=0, traffic_units=0.0,
             weighted_load=0.0, bottleneck_count=0,
             status='failed' if e['link_id'] in failed_set else 'unused') for e in links}
    records = []
    served = disconnected = rerouted = 0
    served_traffic = lost = 0.0
    for item in equipment:
        device = item['device_id']
        route = routes.get(device)
        old = route if original is None else original.get(device)
        traffic = item['traffic_units']
        path = []
        if route:
            served += 1
            served_traffic += traffic
            status = 'unchanged' if route == old else 'rerouted'
            rerouted += int(status == 'rerouted')
            for pair in zip(route, route[1:]):
                link_id = ids[frozenset(pair)]
                path.append(link_id)
                load = loads[link_id]
                load['status'] = 'active'
                load['equipment_count'] += 1
                load['traffic_units'] += traffic
        elif old:
            status = 'disconnected'
            disconnected += 1
            lost += traffic
        else:
            status = 'previously_unserved'
        records.append(dict(equipment_id=item['equipment_id'], status=status,
                            origin_interface=route[0] if route else None,
                            destination_interface=route[-1] if route else None,
                            path=path, hop_count=len(path) if route else None,
                            path_score=scores.get(device)))

    for e in links:
        load = loads[e['link_id']]
        load['weighted_load'] = load['traffic_units'] * e['metric']

    def maxima(indices):
        peak = max((loads[i]['weighted_load'] for i in indices), default=0.0)
        return peak, [i for i in indices if loads[i]['weighted_load'] == peak]

    for row in records:
        _, row['bottleneck_links'] = maxima(row['path'])
        for i in row['bottleneck_links']:
            loads[i]['bottleneck_count'] += 1
    peak, worst = maxima([i for i, load in loads.items() if load['status'] == 'active'])
    network = dict(total_equipment=len(records), served_equipment=served,
                   unserved_equipment=len(records)-served, disconnected_equipment=disconnected,
                   rerouted_equipment=rerouted, total_traffic=sum(e['traffic_units'] for e in equipment),
                   served_traffic=served_traffic, lost_traffic=lost, maximum_weighted_load=peak,
                   bottleneck_links=worst, network_score=score)
    return dict(**metadata, scenario_id=index, failed_links=failed_ids, network=network,
                equipment_paths=records, link_loads=list(loads.values())), routes


def _evaluate_study(metric, baseline, simulations, inventory):
    evaluate = mc.compile_failure_metric_spec(GraphPlanner._metric_spec_text(metric))
    base = baseline['network']
    served, traffic, score = base['served_equipment'], base['served_traffic'], base['network_score']
    types = {item['equipment_id']: item['equipment_type'] for item in inventory}
    for case in [baseline, *simulations]:
        net = case['network']
        case['disconnected_by_type'] = dict(Counter(
            types[row['equipment_id']] for row in case['equipment_paths'] if row['status'] == 'disconnected'))
        case['lost_traffic_pct'] = 100 * net['lost_traffic'] / traffic if traffic else None
        current = net['network_score']
        case['score_change_pct'] = (100 * (current - score) / abs(score)
                                    if score and current is not None else None)
    if not simulations:
        return None
    inputs = dict(baseline_served=served, baseline_traffic=traffic,
                  weights=tuple(c['normalized_weight'] for c in simulations))
    if score is not None:
        inputs['baseline_score'] = score
    for key, field in [('disconnected', 'disconnected_equipment'), ('rerouted', 'rerouted_equipment'),
                       ('lost_traffic', 'lost_traffic'), ('network_scores', 'network_score')]:
        values = tuple(c['network'][field] for c in simulations)
        if None not in values:
            inputs[key] = values
    if served:
        for key in ('disconnected', 'rerouted'):
            inputs[key + '_pct'] = tuple(100 * value / served for value in inputs[key])
    for key in ('lost_traffic_pct', 'score_change_pct'):
        values = tuple(c[key] for c in simulations)
        if None not in values:
            inputs[key] = values
    if (metric == 'weighted_disconnection' and not served) or (metric == 'weighted_traffic_loss' and not traffic):
        return None
    return evaluate(inputs)


def simulate_failures(result, equipment, graph, links, scenarios, path_metric, network_metric,
                      failure_metric='weighted_disconnection'):
    inventory = _equipment(result, equipment)
    ids = {frozenset((e['src'], e['dst'])): e['link_id'] for e in links}
    args = (result, graph, links, ids, inventory,
            mc.compile_path_metric_spec(GraphPlanner._metric_spec_text(path_metric)),
            mc.compile_network_metric_spec(GraphPlanner._metric_spec_text(network_metric)))
    baseline, original = _scenario(0, [], *args, original=None)
    simulations = [_scenario(i, failed, *args, original=original)[0]
                   for i, failed in enumerate(scenarios, 1)]
    # Scale first so that large finite weights cannot overflow their sum.
    weights = [group.get('weight', 1.0) if isinstance(group, dict) else 1.0 for group in scenarios]
    scale = max(weights, default=1.0)
    if scale == 0:
        raise ValueError('At least one scenario weight must be positive')
    total = fsum(w / scale for w in weights)
    for case, weight in zip(simulations, weights):
        share = (weight / scale) / total
        network = case['network']
        case.update(weight=weight, normalized_weight=share, weight_percent=100 * share,
                    weighted_disconnected_equipment=share * network['disconnected_equipment'],
                    weighted_lost_traffic=share * network['lost_traffic'])
    averages = {key: fsum(case['weighted_' + key] for case in simulations)
                for key in ('disconnected_equipment', 'lost_traffic')} if simulations else {}
    failure_score = _evaluate_study(failure_metric, baseline, simulations, inventory)
    identity = [links, inventory, result['planned_nodes']]
    digest = sha256(json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return dict(version=1, solution_hash=digest, path_metric=path_metric, network_metric=network_metric,
                inventory_kind='equipment' if equipment else 'devices', equipment=inventory,
                links=links, baseline=baseline, simulations=simulations, weighted_averages=averages,
                failure_metric=failure_metric, failure_score=failure_score)


def run_study(runtime, store, identity, *, planner_kind, **options):
    state = runtime.planning_runs[identity['project_id']]
    saved = load_planning_result(store, identity, parameter_hash=state.solution_hash, planner=planner_kind)
    if not saved['valid']:
        return saved
    result = saved['result']
    graph, _ = GraphPlanner._saved_parent_graph(result)
    links = _inventory(result, graph)
    if 'scenarios' in options:
        equipment = project_equipment(runtime, OperationOutputs(store, identity))
        data = simulate_failures(result, equipment, graph, links, **options)
    else:
        if 'filename' in options:
            groups = _load(OperationOutputs(store, identity).folder, options['filename'])
            ids = {frozenset((e['src'], e['dst'])) for e in links}
            for group in groups:
                _resolve(group, _resources(result), ids)
        else:
            groups = _generate(result, links, **options)
        data = dict(scenarios=groups)
    return dict(valid=True, issues=[], project_id=identity['project_id'], planner=planner_kind, **data)
