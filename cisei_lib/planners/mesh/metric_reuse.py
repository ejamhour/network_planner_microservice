"""Compatible construction costs, independent of routing and Features storage."""
from copy import deepcopy
from hashlib import sha256
import json
from math import isfinite


def pair(src, dst):
    return tuple(sorted((src, dst)))


def identity(graph, src, dst):
    nodes = {n.node_id:n for n in graph.rpl_nodes}
    a, b = (nodes[n] for n in pair(src, dst))
    spec = graph.scenario.metric_specs_by_tech.get(a.extra['tech'])
    if callable(spec):
        return None  # No stable persistent identity for arbitrary Python code.
    if isinstance(spec, dict):
        spec = spec.get('spec', spec.get('formula'))
    if spec is None:
        return None
    # Without both bases, gain may depend on a signed angle in raw Features.
    # A geometry-only identity cannot certify that cost.
    if (any(graph.antenna_catalog[n.extra['antenna_id']].model_id for n in (a, b))
            and any(graph.nodes[n.extra['site_id']].site.terrain_elevation_m is None for n in (a, b))):
        return None
    terminals = []
    for node in (a, b):
        extra = node.extra
        terminals.append({'id':node.node_id, 'tech':extra['tech'], 'frequency':extra['freq_mhz'],
            'position':[round(float(v), 9) for v in graph.nodes[extra['site_id']].site.geo_pos],
            'antenna':graph.antenna_catalog[extra['antenna_id']].to_dict()})
    payload = [terminals, graph._metric_record(a,b,{}), graph._metric_record(b,a,{}),
               graph._metric_spec_text(str(spec))]
    return sha256(json.dumps(payload,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def record(graph, src, dst, cost, *, symmetric, accepted=False, source=None):
    digest = identity(graph, src, dst)
    if digest is None:
        return None
    return {'src':src, 'dst':dst, 'metric':float(cost), 'identity':digest,
            'assume_symmetric_features':bool(symmetric), 'bidirectional':True,
            'accepted':accepted, 'origin':'mesh_construction', 'feature_source':source,
            'features_direction':[src,dst]}


def merge(registry, rows, *, accepted=False):
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('identity'), str):
            raise ValueError('Invalid construction metric identity')
        value = row.get('metric')
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not isfinite(value) or value < 1:
            raise ValueError('Invalid construction RF metric')
        key = pair(row['src'],row['dst'])
        if accepted or key not in registry or not registry[key].get('accepted'):
            registry[key] = {**deepcopy(row), 'accepted':accepted or bool(row.get('accepted'))}


def merge_result(registry, result, *, accepted=False):
    rows = result.get('mesh_search',{}).get('evaluated_metrics',[])
    merge(registry, rows)
    if accepted:
        chosen = {pair(e['src'],e['dst']) for e in result['planned_edges']}
        merge(registry, [row for row in rows if pair(row['src'],row['dst']) in chosen], accepted=True)


def restore(report, *, symmetric):
    registry = {}
    if 'construction_metrics' in report:
        merge(registry, report['construction_metrics'])
        return registry
    # Older projects retain path costs and radio/metric inputs in their studies.
    # Recover those costs, never substitute subsequently recomputed final costs.
    from cisei_lib.planners.graph.graph_planner import GraphPlanner
    from cisei_lib.planners.shared.planning_scenario import PlanningScenario
    iterations = report.get('iterations',[])
    if len(iterations) > 1:
        first = iterations[0]
        graph = GraphPlanner(PlanningScenario.from_config_dict(first['scenario']))
        rows = [record(graph,e['src'],e['dst'],e['metric'],symmetric=symmetric,accepted=True)
                for e in first['result']['planned_edges'] if e.get('metric',0)>=1]
        for row in rows:
            if row is not None:
                row['features_direction'] = None  # Legacy path reports did not retain raw Features orientation.
        merge(registry,[r for r in rows if r is not None],accepted=True)
    for step in report.get('steps',[]):
        index = step.get('base_iteration')
        if type(index) is not int or not 0 <= index < len(iterations):
            continue
        base = iterations[index]['scenario']
        for trial in step.get('attempts',[]):
            result = trial.get('result',{})
            ids = {n['site_id'] for n in result.get('rpl_nodes',[])}
            if not ids:
                continue
            sites = {s['site_id']:s for s in base['sites'] if s['site_id'] in ids}
            sites.update({s['site_id']:s for s in trial.get('repeater_sites',[]) if s['site_id'] in ids})
            if set(sites) != ids:
                continue
            config = {**base, 'sites':list(sites.values()), 'net':{}}
            config.pop('instances',None); config.pop('overrides',None)
            graph = GraphPlanner(PlanningScenario.from_config_dict(config))
            policy = result.get('mesh_search',{}).get('assume_symmetric_features',
                step.get('effective_options',step.get('settings',{})).get('assume_symmetric_features',symmetric))
            rows = [record(graph,e['src'],e['dst'],e['metric'],symmetric=policy)
                    for e in result.get('planned_edges',[]) if e.get('metric',0)>=1]
            for row in rows:
                if row is not None:
                    row['features_direction'] = None
            applied = step.get('applied_iteration') is not None and trial.get('destination') == step.get('selected_destination')
            merge(registry,[r for r in rows if r is not None],accepted=applied)
    return registry


def reusable(mesh, graph, body):
    if (not body.bidirectional or body.feature_group != 'full'
            or body.feature_cache_name not in (None,'default')):
        return {}
    result = {}
    for src,dst in graph.candidate_edges:
        row = mesh.construction_metrics.get(pair(src,dst))
        if (row and (row.get('feature_source') is None or row['feature_source'] == (body.geo_base_url or '').rstrip('/'))
                and row.get('bidirectional') is True
                and row['assume_symmetric_features'] == bool(body.assume_symmetric_features)
                and identity(graph,src,dst) == row['identity']):
            result[(src,dst)] = row
    return result
