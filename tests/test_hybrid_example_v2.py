"""Two-phase hybrid planning, with input replacements and cache-only transfer."""
from pathlib import Path
import shutil
import json

from cisei_planning_sdk_v2.authoring import prepare_derived_project
from cisei_planning_sdk_v2.jupyter import compute_cell_metrics, compute_graph_metrics
from cisei_planning_sdk_v2.jupyter import show_graph_candidates, show_graph_metrics, show_graph_solution
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session

ROOT=Path(__file__).resolve().parents[1]


def test_two_phases_recompute_topology_but_reuse_compatible_lte_features(runtime_session,tmp_path):
    _,api,runtime=runtime_session
    sdk=sdk_for(tmp_path/'client',api)
    one=sdk.workspace/'projects/LTE_hybrid_phase1';one.mkdir()
    for name in ('scenario.toml','nodes.csv'):
        shutil.copyfile(ROOT/'examples_v2/projects/LTE_hybrid_phase1'/name,one/name)
    phase1=sdk.open_project(one);phase1.sync()
    assert phase1.validate()['valid'] and phase1.build()['valid'] and phase1.activate()['valid']
    assert phase1.cell.build_candidate_edges(degree=3)['valid']
    # One selected client has satisfactory LTE; all others require Wi-SUN equipment.
    import csv
    good=next(row for row in csv.DictReader((one/'nodes.csv').open()) if row['device_profile']=='lte_leaf')
    calls=[]
    class Geo:
        async def get_features(self,tx,rx,**kw):
            calls.append(kw)
            loss=120 if abs(rx[0]-float(good['lat']))<1e-8 else 160
            if kw['freq_mhz']==915:loss=100
            return {'fspl':float(loss),'delta_diffra':0.0,'dist_m':1000.0}
    async def pool(**kw):return Geo()
    runtime.get_geo_pool=pool
    assert compute_cell_metrics(phase1,feature_group='terrain_propagation',geo_base_url='http://features.test',batch_size=200)['complete']
    assert phase1.cell.solve(parent_set_size=2)['valid']
    old_files={name:(one/name).read_bytes() for name in ('scenario.toml','nodes.csv','result.json')}
    phase1.close()
    two=sdk.workspace/'projects/LTE_hybrid_phase2';two.mkdir()
    recipe=two/'extension.toml'
    shutil.copyfile(ROOT/'examples_v2/projects/LTE_hybrid_phase2/extension.toml',recipe)
    report=prepare_derived_project(phase1,two,recipe=recipe)
    assert sum(r['new_profile']=='lte_wisun_gateway' for r in report['replacements'])==1
    phase2=sdk.open_project(two);phase2.sync()
    assert phase2.validate()['valid']
    transferred=phase2.restore_features_from(phase1.path)
    assert transferred['valid'],transferred
    assert transferred['restored']['features']
    assert not any(value for key,value in transferred['restored'].items() if key!='features')
    assert not (two/'result.json').exists() and not (two/'compiled_scenario.json').exists()
    assert phase2.build()['valid'] and phase2.activate()['valid']
    candidates=phase2.graph.build_candidate_edges(preserve_existing=False)
    assert candidates['valid'] and any(edge.get('src_tech')=='lte' and edge.get('kind')=='rf' for edge in candidates['candidate_edges'])
    assert any(edge.get('src_tech')=='wisun' and edge.get('kind')=='rf' for edge in candidates['candidate_edges'])
    assert not phase2.graph.get_solution()['valid']
    initial=len(calls)
    metrics=compute_graph_metrics(phase2,feature_group='terrain_propagation',geo_base_url='http://features.test',batch_size=500)
    assert metrics['valid'] and metrics['complete'],metrics
    assert len(calls)>initial
    assert all(call['freq_mhz']==915 for call in calls[initial:])
    solution=phase2.graph.solve(parent_set_size=2)
    assert solution['valid']
    view=show_graph_candidates(candidates)
    assert show_graph_metrics(metrics) is view
    assert view._payload['network']['metrics']
    assert 'hybrid' in show_graph_solution(phase2,solution).to_html().lower()
    assert all((one/name).read_bytes()==value for name,value in old_files.items())
    phase2.close()


def test_cache_transfer_detects_changed_source_files_before_request(runtime_session,tmp_path):
    _,api,runtime=runtime_session
    from test_placement_output import make_project
    import pytest
    project,_=make_project(sdk_for(tmp_path/'client',api),metric_spec='version=1\nresult="metric"\n[expressions]\nmetric="1.0"')
    assert project.cell.compute_metrics(geo_base_url='http://features.test')['complete']
    project.close()
    destination=project._client.open_project(project.path.parent/'another')
    (project.path/'outputs/features/index.json').write_text('{}')
    with pytest.raises(ValueError,match='differs'):
        destination.restore_features_from(project)


def test_phase2_can_open_from_saved_folder_without_phase1_handle(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from cisei_planning_sdk_v2.jupyter import replanning
    folder=tmp_path/'phase2';folder.mkdir()
    saved=tmp_path/'phase1';saved.mkdir()
    calls=[]
    def stage(name):
        def perform(*a,**kw):calls.append((name,a));return {'valid':True}
        return perform
    project=SimpleNamespace(path=folder,sync=stage('sync'),validate=stage('validate'),
        restore_features_from=stage('features'),build=stage('build'),activate=stage('activate'),
        status=lambda **kw:{'operations':{'restore':{'ready':True},'activate':{'ready':False}}})
    monkeypatch.setattr(replanning,'_example_client',lambda *a,**kw:(object(),folder))
    monkeypatch.setattr(replanning,'_open_local_project',lambda *a:project)
    assert replanning.open_source_example('phase2',features_from=saved) is project
    assert [name for name,args in calls]==['sync','validate','features','build','activate']
    assert calls[2][1]==(saved,)


def test_prepared_destination_error_is_actionable():
    from cisei_planning_sdk_v2.jupyter.feedback import error_message
    error=FileExistsError('Phase 2 is already prepared. Skip preparation and open the existing study.')
    assert error_message(error,'Generic failure')==str(error)
