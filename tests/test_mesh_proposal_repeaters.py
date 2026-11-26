"""A proposal introducing infrastructure must be portable strict JSON."""
import json
from test_project_storage import storage
from test_project_runtime import runtime_session, worker_disconnect
from test_project_mesh import mesh_project


def test_proposal_with_new_repeater_is_json_safe_and_reopenable(mesh_project):
    _, _, runtime, project, _ = mesh_project
    initial = project.mesh.add_repeaters(max_rounds=None, max_repeaters=0, hard_limit=5,
                                        geo_base_url='http://features.test')
    assert initial['valid'], initial
    assert initial['result']['mesh_network']['selected_repeaters'] == []
    proposal = project.mesh.propose_link('a:d0:i0', 'root:d0:i0', max_repeaters=2,
                                       geo_base_url='http://features.test')
    assert proposal['valid'] and proposal['can_apply'], proposal
    state = project.mesh.get_proposal()
    path = project.path / f"outputs/mesh/proposals/{state['proposal_id']}/proposal.json"
    document = json.loads(path.read_bytes())
    search = document['step']['attempts'][0]['result']['mesh_search']
    assert search['repeaters'] == ['p']
    json.dumps(document, allow_nan=False)
    worker_disconnect(runtime)
    assert project.activate()['checkpoint_restored']
    assert project.mesh.get_proposal()['state'] == 'awaiting_decision'
    applied = project.mesh.apply_proposal(state['proposal_id'])
    assert applied['valid'], applied
