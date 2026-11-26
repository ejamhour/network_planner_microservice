"""Portable equipment reports and presentation metadata; no new network nodes."""
import json
from copy import deepcopy

import pytest
import tomlkit

from cisei_lib.planners import GraphPlanner
from cisei_planning_sdk_v2.ui import NetworkView, VisNetworkView
from test_sdk_viewers import network, Payload
from test_project_storage import storage
from test_project_runtime import runtime_session, worker_disconnect
from test_project_mesh import mesh_project


def test_viewers_embed_equipment_from_reports_or_explicit_old_csv(network,tmp_path):
    rows=[{'equipment_id':'DA-001','equipment_type':'DA','device_id':'a:d0','traffic_units':'1'},
          {'equipment_id':'AMI-001','equipment_type':'AMI','device_id':'a:d0','traffic_units':'12'}]
    network['attached_equipment']=rows
    network['rpl_nodes'][2].update(node_id='a:d0:i1',device_id='a:d0')
    original=deepcopy(network)
    for renderer in (NetworkView,VisNetworkView):
        payload=Payload(renderer(network).to_html()).value
        assert payload['network']['attached_equipment']==rows
        assert [n['device_id'] for n in payload['network']['nodes']].count('a:d0')==2
    csv=tmp_path/'equipment.csv';csv.write_text('equipment_id,equipment_type,device_id,traffic_units\nDA-001,DA,a:d0,1\nAMI-001,AMI,a:d0,12\n')
    old={k:v for k,v in network.items() if k!='attached_equipment'}
    assert Payload(VisNetworkView(old).to_html()).value['network']['attached_equipment'] is None
    assert Payload(VisNetworkView(old,attached_equipment=csv).to_html()).value['network']['attached_equipment']==rows
    assert network==original
    with pytest.raises(ValueError,match='device_id'):
        NetworkView(old,attached_equipment=[{'equipment_id':'broken'}])


def test_server_mesh_boundaries_and_saved_result_publish_inventory(mesh_project,monkeypatch):
    store,_,runtime,project,_=mesh_project
    project.close()
    document=tomlkit.parse(project.scenario_path.read_text())
    document['files']['attached_equipment']='attached_equipment.csv'
    project.scenario_path.write_text(tomlkit.dumps(document))
    (project.path/'attached_equipment.csv').write_text('equipment_id,equipment_type,device_id,traffic_units\nDA-001,DA,a:d0,1\nAMI-001,AMI,a:d0,12\n')
    project=project._client.open_project(project.path,mode='new')
    project.sync();assert project.build()['valid'];assert project.activate()['valid']
    from app.project_runtime import planning_checkpoints
    read_inventory=planning_checkpoints.read_project_equipment
    reads=[]
    def track_read(*args,**kwargs):
        reads.append(True)
        return read_inventory(*args,**kwargs)
    monkeypatch.setattr(planning_checkpoints,'read_project_equipment',track_read)
    report=project.mesh.add_repeaters(geo_base_url='http://features.test',poll_interval=.01)
    assert report['valid']
    stage=json.loads((project.path/'outputs/mesh_preparation.json').read_text())
    checkpoint=json.loads((project.path/'outputs/planning/checkpoint.json').read_text())
    rows=stage['attached_equipment']
    assert len(rows)==2 and rows[1]['traffic_units']=='12'
    assert checkpoint['attached_equipment']==rows
    assert Payload(VisNetworkView.from_project(project.path).to_html()).value['network']['attached_equipment']==rows
    candidates=project.mesh.build_candidate_edges()
    project.mesh.compute_metrics(edge_metrics=[{'src':e['src'],'dst':e['dst'],'metric':1} for e in candidates['candidate_edges']])
    solved=project.mesh.solve()
    assert solved['attached_equipment']==rows
    result=json.loads((project.path/'result.json').read_text())
    assert result['attached_equipment']==rows
    assert project.mesh.get_solution()['attached_equipment']==rows
    # Older reusable results gain portable metadata without repeating a solve.
    from cisei_lib.project_io.planning_results import save_planning_result
    older=deepcopy(result);older.pop('attached_equipment')
    save_planning_result(store,{'project_id':project.project_id,'project_path':project.project_path},runtime.active_project,older)
    with monkeypatch.context() as patch:
        patch.setattr(GraphPlanner,'run_rpl',lambda *a,**kw:pytest.fail('Metadata backfill must not solve'))
        reused=project.mesh.solve()
    assert reused['reused'] and reused['attached_equipment']==rows
    assert project.mesh.remove_unused_repeaters()['attached_equipment']==rows
    assert len(reads)==1  # Do not repeatedly parse the compiled file/inventory.
    worker_disconnect(runtime)
    assert project.activate()['valid']
    assert project.mesh.get_solution()['attached_equipment']==rows
    monkeypatch.setattr(GraphPlanner,'run_rpl',lambda *a,**kw:pytest.fail('Metadata reuse must not solve'))
    assert project.mesh.solve()['attached_equipment']==rows
    assert len(reads)==2  # A fresh activation reloads its own inventory once.
