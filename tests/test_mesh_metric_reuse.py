"""Construction decisions survive final candidate ordering and metric batching."""
import json
from types import SimpleNamespace
import pytest
from cisei_lib.planners import GraphPlanner
from cisei_lib.planners.mesh import metric_reuse
from test_project_storage import storage
from test_project_runtime import runtime_session, worker_disconnect
from test_project_mesh import mesh_project


def test_final_batches_skip_studied_links_and_preserve_connectivity_on_reopen(mesh_project,monkeypatch):
    _, _, runtime, project, _ = mesh_project
    report = project.mesh.add_repeaters(geo_base_url='http://features.test')
    assert report['valid']
    saved = json.loads((project.path/'outputs/mesh_preparation.json').read_text())['mesh_network']
    original_nodes = {n['node_id'] for n in saved['latest_network']['planned_nodes']}
    project.mesh.build_candidate_edges(preserve_existing=False)
    mesh = runtime.mesh_planners[project.project_id]
    graph = runtime.planning_planners[project.project_id]
    policy = SimpleNamespace(bidirectional=True, assume_symmetric_features=mesh.assume_symmetric_features,
                            feature_group='full',feature_cache_name=None,geo_base_url='http://features.test')
    reusable = metric_reuse.reusable(mesh,graph,policy)
    assert reusable
    examined = []
    async def compute_only_new(self,geo,candidate_edges=None,**kwargs):
        edges = list(candidate_edges)
        assert not set(edges) & set(reusable), 'Construction links were evaluated again'
        examined.extend(edges)
        self.edge_metrics.update({edge:99.0 for edge in edges})
        self.rpl = None
        return {edge:99.0 for edge in edges}
    monkeypatch.setattr(GraphPlanner,'compute_edge_metrics',compute_only_new)
    offset = 0
    while True:
        result = project.mesh.compute_metrics(batch_size=2,batch_offset=offset,geo_base_url='http://features.test')
        assert result['valid']
        assert result['metric_reuse']['reused_construction'] + result['metric_reuse']['evaluated'] <= 2
        if result['complete']:break
        offset = result['batch']['next_offset']
    assert set(examined) == set(graph.candidate_edges) - set(reusable)
    assert all(graph.edge_metrics[edge]==row['metric'] for edge,row in reusable.items())
    assert project.mesh.solve(parent_set_size=2,max_edge_metric=4)['valid']
    solution = json.loads((project.path/'result.json').read_text())
    assert original_nodes <= {n['node_id'] for n in solution['planned_nodes']}
    worker_disconnect(runtime)
    assert project.activate()['valid']
    again = project.mesh.compute_metrics(geo_base_url='http://features.test')
    assert again['valid'] and again['metric_reuse']['reused_construction'] == len(reusable)


def test_radio_metric_and_policy_changes_disable_reuse(mesh_project):
    _, _, runtime, project, _ = mesh_project
    project.mesh.add_repeaters(geo_base_url='http://features.test')
    project.mesh.build_candidate_edges()
    mesh = runtime.mesh_planners[project.project_id]; graph=mesh.graph
    policy = SimpleNamespace(bidirectional=True,assume_symmetric_features=mesh.assume_symmetric_features,
                             feature_group='full',feature_cache_name=None,geo_base_url='http://features.test')
    candidates = metric_reuse.reusable(mesh,graph,policy)
    assert candidates
    edge = next(iter(candidates)); nodes={n.node_id:n for n in graph.rpl_nodes}
    node=nodes[edge[0]]; power=node.extra['tx_power_dbm'];node.extra['tx_power_dbm']=power+1
    assert edge not in metric_reuse.reusable(mesh,graph,policy)
    node.extra['tx_power_dbm']=power
    site=graph.nodes[node.extra['site_id']].site
    longitude=site.lon;site.lon=longitude+.001
    assert edge not in metric_reuse.reusable(mesh,graph,policy)
    site.lon=longitude
    antenna=graph.antenna_catalog[node.extra['antenna_id']]; gain=antenna.gain_dbi;antenna.gain_dbi=gain+1
    assert edge not in metric_reuse.reusable(mesh,graph,policy)
    antenna.gain_dbi=gain
    policy.assume_symmetric_features=not policy.assume_symmetric_features
    assert not metric_reuse.reusable(mesh,graph,policy)
    policy.assume_symmetric_features=mesh.assume_symmetric_features
    policy.geo_base_url='http://different.test'
    assert not metric_reuse.reusable(mesh,graph,policy)
    policy.geo_base_url='http://features.test'
    policy.feature_cache_name='fresh'
    assert not metric_reuse.reusable(mesh,graph,policy)
    policy.feature_cache_name=None
    tech=node.extra['tech'];spec=graph.scenario.metric_specs_by_tech[tech]
    text=graph._metric_spec_text(spec.get('spec',spec.get('formula')) if isinstance(spec,dict) else spec)
    graph.scenario.metric_specs_by_tech[tech]={'spec':text+'\n# changed definition\n'}
    assert edge not in metric_reuse.reusable(mesh,graph,policy)


def test_legacy_studies_recover_original_costs_instead_of_final_metrics(mesh_project):
    _, _, runtime, project, _ = mesh_project
    project.mesh.add_repeaters(geo_base_url='http://features.test')
    report=json.loads((project.path/'outputs/mesh_preparation.json').read_text())['mesh_network']
    expected={metric_reuse.pair(e['src'],e['dst']):e['metric'] for e in report['iterations'][-1]['result']['planned_edges']}
    report.pop('construction_metrics')
    for step in report['steps']:
        for trial in step['attempts']:
            trial['result']['mesh_search'].pop('evaluated_metrics',None)
    # Final costs may have drifted; recovery must use original study results.
    report['metric_edges']=[{'src':a,'dst':b,'metric':99.0} for a,b in expected]
    recovered=metric_reuse.restore(report,symmetric=False)
    for key,cost in expected.items():
        assert recovered[key]['metric']==cost


def test_preserve_existing_recovers_construction_offers_when_scenario_edges_are_empty(mesh_project):
    from cisei_lib.planners import PlanningScenario
    _, _, runtime, project, _ = mesh_project
    project.mesh.add_repeaters(geo_base_url='http://features.test')
    mesh=runtime.mesh_planners[project.project_id]
    expected={metric_reuse.pair(r['src'],r['dst']) for r in mesh.construction_metrics.values() if r.get('accepted')}
    config=mesh.graph.scenario.to_config_dict(include_sites=True)
    config['net']['candidate_edges']=[]  # Same representation used by graph checkpoints.
    mesh.graph=GraphPlanner(PlanningScenario.from_config_dict(config))
    mesh.build_candidate_edges(preserve_existing=True)
    assert expected <= {metric_reuse.pair(*edge) for edge in mesh.graph.candidate_edges}
