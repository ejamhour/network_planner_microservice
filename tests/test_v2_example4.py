"""Validate the migrated single-demand, alternative-POP Mesh study."""
import ast
import json
from pathlib import Path
import shutil

from test_project_storage import sdk_for, storage
from test_project_runtime import runtime_session

ROOT=Path(__file__).resolve().parents[1]
PROJECT=ROOT/'examples_v2/projects/v2_example_4_mesh_basic'


def test_example4_cells_use_sdk_v2_and_one_project():
    n=json.loads((ROOT/'examples_v2/notebooks/v2_example_4_mesh_tutorial.ipynb').read_text())
    code=[''.join(c['source']) for c in n['cells'] if c['cell_type']=='code']
    for cell in code:
        ast.parse(cell)
        assert 'def ' not in cell and 'plan_mesh_link(' not in cell
    assert sum('client.open_project(' in c for c in code)==1
    assert sum('max_rounds=1' in c for c in code)==2
    assert any('VisNetworkView.from_configuration(' in c for c in code)
    assert any('studies/direct_baseline.json' in c for c in code)
    assert any('parent_candidates=2' in c for c in code)
    assert any('feature_group="full"' in c for c in code)


def test_example4_supports_both_pops_in_one_mesh_problem(runtime_session,tmp_path):
    _,api,runtime=runtime_session
    sdk=sdk_for(tmp_path/'client',api)
    folder=sdk.workspace/'projects/v2_example_4_mesh_basic';folder.mkdir(parents=True)
    for name in ('scenario.toml','nodes.csv','poles.csv'):shutil.copyfile(PROJECT/name,folder/name)
    shutil.copytree(PROJECT/'metrics',folder/'metrics')
    before={n:(folder/n).read_bytes() for n in ('scenario.toml','nodes.csv','poles.csv')}
    p=sdk.open_project(folder);p.sync()
    assert p.validate()['valid'] and p.build()['valid'] and p.activate()['valid']
    class Geo:
        async def get_features(self,*a,**kw):
            return {'dist_m':1000,'terrain_peak':{'vv_0':0.1},'terrain_peaks_vv':[]}
        async def point_samples(self,points,**kw):return [700.]*len(points)
    async def pool(**kw):return Geo()
    runtime.get_geo_pool=pool
    direct=p.graph.build_candidate_edges(preserve_existing=False)
    assert direct['valid'] and len(direct['candidate_edges'])==4
    assert p.graph.compute_metrics(geo_base_url='http://features.test',feature_group='full')['complete']
    assert p.graph.solve(max_edge_metric=2,parent_set_size=2)['valid']
    assert p.graph.save_result(folder/'studies/direct_baseline.json')['valid']
    preparation=p.mesh.add_repeaters(geo_base_url='http://features.test',parent_candidates=2,max_rounds=1)
    assert preparation['valid'],preparation.get('issues')
    assert preparation['rounds_completed']==1
    assert preparation['expansion_status']=='paused'
    continued=p.mesh.add_repeaters(geo_base_url='http://features.test',max_rounds=1)
    assert continued['valid'] and continued['rounds_completed']==1
    assert continued['expansion_status']=='complete'
    assert (folder/'studies/direct_baseline.json').exists()
    candidates=p.mesh.build_candidate_edges(preserve_existing=False)
    assert candidates['valid']
    assert p.mesh.compute_metrics(geo_base_url='http://features.test',feature_group='full')['complete']
    assert p.mesh.solve(max_edge_metric=2,parent_set_size=2)['valid']
    result=json.loads((folder/'result.json').read_text())
    latest=result['mesh_network']['latest_network']
    roots={n['site_id'] for n in latest['rpl_nodes'] if n.get('connected')}
    assert roots=={'guaira','italia'}
    assert not any(n.get('rpl_relay') for n in latest['rpl_nodes'] if n.get('site_id') in {'copel','west_leaf_synthetic'})
    assert not any(n.get('parent') in {'copel:d0:i0','west_leaf_synthetic:d0:i0'} for n in latest['planned_nodes'])
    copel=next(n for n in latest['planned_nodes'] if n['site_id']=='copel')
    assert copel['parent'] in {'guaira:d0:i0','italia:d0:i0'}
    west=next(n for n in latest['planned_nodes'] if n['site_id']=='west_leaf_synthetic')
    assert west['parent'] is not None
    assert p.mesh.remove_unused_repeaters()['valid']
    assert before=={n:(folder/n).read_bytes() for n in before}


def test_example4_metric_rejects_only_hops_above_documented_boundary():
    from cisei_lib.planners.shared.metric_compiler import compile_metric_spec
    metric=compile_metric_spec((PROJECT/'metrics/terrain_hop_limit.toml').read_text())
    def cost(distance):
        return metric({'features':{'terrain_peak':{'vv_0':0.1},'dist_m':distance}})
    assert cost(3999)==1.0
    assert cost(4000)==1.0
    assert cost(4000.1)==1000000.0
