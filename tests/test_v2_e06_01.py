"""E06-01 input fidelity and project-bound saved path evaluation."""
import ast
import csv
import json
from pathlib import Path

import pytest
import tomlkit

from test_project_storage import storage
from test_project_runtime import runtime_session, worker_disconnect
from test_project_mesh import mesh_project, prepare

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'examples/projects/e06_agu_redesign'
PROJECT=ROOT/'examples_v2/projects/v2_e06_agu_redesign'


def test_e06_migration_preserves_inventory_metric_and_notebook_phases(tmp_path):
    for name in ('nodes.csv','poles.csv','attached_equipment.csv','antenna_placements.toml'):
        assert (PROJECT/name).read_bytes()==(SOURCE/name).read_bytes()
    assert len(list(csv.DictReader((PROJECT/'nodes.csv').open())))==33
    assert len(list(csv.DictReader((PROJECT/'poles.csv').open())))==22078
    assert len(list(csv.DictReader((PROJECT/'attached_equipment.csv').open())))==39
    old=tomlkit.parse((SOURCE/'scenario.toml').read_text()).unwrap()
    metric=tomlkit.parse((PROJECT/'metrics/e06_ge_rssi_rank.toml').read_text()).unwrap()
    assert metric==tomlkit.parse(old['metrics']['ge_mesh']['spec']).unwrap()
    from cisei_lib.project_io import build_scenario
    import shutil
    for name in ('scenario.toml','nodes.csv','poles.csv','attached_equipment.csv','antenna_placements.toml'):
        shutil.copyfile(PROJECT/name,tmp_path/name)
    shutil.copytree(PROJECT/'metrics',tmp_path/'metrics')
    compiled=json.loads(build_scenario(tmp_path).read_text())
    assert len(compiled['sites'])==33
    n=json.loads((ROOT/'examples_v2/notebooks/v2_e06_01_agu_projeto_completo.ipynb').read_text())
    code=[''.join(c['source']) for c in n['cells'] if c['cell_type']=='code']
    for cell in code:
        ast.parse(cell)
        assert 'def ' not in cell and 'upload_configuration(' not in cell
    text='\n'.join(code)
    assert 'configure_context(' in code[1]
    assert 'FEATURES_URL' not in text and 'geo_base_url=' not in text
    assert 'geo_timeout=' not in text
    assert 'features_timeout=300.0' in code[1]
    for call in ('add_mesh_repeaters(', 'LinkInspectionAndReplanningControl(', 'compute_mesh_metrics(',
                 'evaluate_paths(', 'remove_unused_repeaters(', 'project.mesh.solve('):
        assert call in text


def test_mesh_path_evaluation_reuses_solution_and_preserves_scores_on_reopen(mesh_project,monkeypatch):
    _,_,runtime,p,_=mesh_project
    costs=prepare(p)
    runtime.project_equipment=[{'equipment_id':'ea','equipment_type':'DA','device_id':'a:d0','traffic_units':12},
                               {'equipment_id':'eb','equipment_type':'AMI','device_id':'b:d0','traffic_units':3}]
    assert p.mesh.compute_metrics(edge_metrics=costs)['complete']
    assert p.mesh.solve()['valid']
    assert p.status()['operations']['mesh.evaluate_paths']['ready']
    before=json.loads((p.path/'result.json').read_text())
    from cisei_lib.planners import GraphPlanner
    def forbidden(*a,**kw):pytest.fail('Evaluation must not run planning or Features')
    monkeypatch.setattr(GraphPlanner,'run_rpl',forbidden)
    report=p.mesh.evaluate_paths()
    assert report['valid'],report
    evaluation=report['network_evaluation']
    assert evaluation['network_score']==7.5
    assert sorted(evaluation['path_scores'].values())==[3.0,12.0]
    saved=json.loads((p.path/'result.json').read_text())
    assert saved['network_evaluation']==evaluation
    assert saved['planned_edges']==before['planned_edges']
    assert saved['planned_nodes']==before['planned_nodes']
    assert saved['project_run']==before['project_run']
    from cisei_planning_sdk_v2.ui import PathEvaluationView
    assert '7.5' in PathEvaluationView(saved).to_html()
    worker_disconnect(runtime)
    assert p.activate()['valid']
    assert p.mesh.get_result()['result']['network_evaluation']==evaluation
    assert p.status()['operations']['mesh.evaluate_paths']['ready']
    assert p.mesh.evaluate_paths()['valid']


def test_failed_evaluation_does_not_overwrite_saved_result(mesh_project):
    _,_,_,p,_=mesh_project
    costs=prepare(p);p.mesh.compute_metrics(edge_metrics=costs);p.mesh.solve()
    before=(p.path/'result.json').read_bytes()
    report=p.mesh.evaluate_paths(path_metric='missing_metric')
    assert not report['valid']
    assert (p.path/'result.json').read_bytes()==before
    from requests import HTTPError
    with pytest.raises(HTTPError):
        p.mesh.evaluate_paths(path_metric='../private')


def test_mesh_progress_adapter_keeps_callbacks_out_of_notebook(monkeypatch):
    from types import SimpleNamespace
    from cisei_planning_sdk_v2.jupyter import mesh as ui
    shown=[];calls=[]
    monkeypatch.setattr(ui,'display',lambda widget:shown.append(widget))
    def add(**options):
        calls.append(options)
        options['on_progress']({'stage':'link_study','source':'radio<1>','pending':31})
        assert 'radio&lt;1&gt;' in shown[0].value
        return {'valid':True,'expansion_status':'paused','rounds_completed':1}
    p=SimpleNamespace(mesh=SimpleNamespace(add_repeaters=add))
    assert ui.add_mesh_repeaters(p,max_rounds=1)['expansion_status']=='paused'
    assert calls[0]['max_rounds']==1
    assert 'paused' in shown[0].value
    shown[0].close()
