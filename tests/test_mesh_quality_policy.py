"""Target retries precede explicit fallback acceptance, including cold recovery."""
import pytest
from pydantic import ValidationError

from cisei_lib.planners.mesh.options import MeshNetworkOptions
from test_project_storage import storage
from test_project_runtime import runtime_session, worker_disconnect
from test_project_mesh import mesh_project


@pytest.mark.parametrize('limit,connected', [(None, False), (3, False), (5, True)])
def test_fallback_requires_explicit_sufficient_limit(mesh_project, limit, connected):
    _, _, runtime, project, _ = mesh_project
    report = project.mesh.add_repeaters(max_rounds=None, max_repeaters=0,
        segment_threshold=2, hard_limit=limit, geo_base_url='http://features.test')
    assert report['valid'], report
    quality = report['result']['mesh_network']['quality']
    assert bool(quality['needs_improvement']) is connected
    assert bool(quality['disconnected']) is not connected
    if connected:
        assert report['rounds_completed'] == 2
        assert {edge['metric'] for edge in quality['segments_above_target']} == {4}
        assert any(issue['code'] == 'mesh_quality_target_unmet' for issue in report['issues'])
        assert project.mesh.build_candidate_edges()['valid']
        candidates = project.mesh.get_candidate_edges()['candidate_edges']
        assert project.mesh.compute_metrics(edge_metrics=[{**edge, 'metric': 4} for edge in candidates])['complete']
        rejected = project.mesh.solve(max_edge_metric=6)
        assert not rejected['valid'] and rejected['issues'][0]['code'] == 'mesh_hard_limit_exceeded'
        solved = project.mesh.solve()
        assert solved['valid'] and not solved['mesh_network']['quality']['disconnected']
        assert solved['mesh_network']['quality']['needs_improvement']
        assert project.mesh.remove_unused_repeaters()['valid']
        worker_disconnect(runtime)
        assert project.activate()['checkpoint_restored']
        assert project.mesh.get_solution()['mesh_network']['quality']['needs_improvement']


def test_deeper_retry_wins_before_fallback(mesh_project):
    _, _, _, project, _ = mesh_project
    first = project.mesh.add_repeaters(max_rounds=2, max_repeaters=0, hard_limit=5,
        retry_configs=[{'max_repeaters': 2}], geo_base_url='http://features.test')
    assert first['valid'] and first['expansion_status'] == 'paused'
    assert not first['result']['mesh_network']['quality']['needs_improvement']
    assert first['result']['mesh_network']['quality']['disconnected']
    final = project.mesh.add_repeaters(max_rounds=None, geo_base_url='http://features.test')
    assert final['valid'], final
    quality = final['result']['mesh_network']['quality']
    assert not quality['needs_improvement'] and not quality['disconnected']
    assert final['result']['mesh_network']['selected_repeaters'] == ['p']


def test_accepted_weak_nodes_remain_replannable(mesh_project):
    _, _, _, project, _ = mesh_project
    first = project.mesh.add_repeaters(max_rounds=None, max_repeaters=0, hard_limit=5,
                                     geo_base_url='http://features.test')
    assert first['result']['mesh_network']['quality']['needs_improvement']
    final = project.mesh.add_repeaters(max_rounds=None, max_repeaters=2,
                                     geo_base_url='http://features.test')
    assert final['valid'], final
    assert final['rounds_completed'] > 0
    assert not final['result']['mesh_network']['quality']['needs_improvement']
    assert not final['result']['mesh_network']['quality']['disconnected']


def test_hard_limit_cannot_be_stricter_than_quality_target():
    with pytest.raises(ValidationError, match='hard_limit'):
        MeshNetworkOptions(segment_threshold=3, hard_limit=2)


def test_manual_fallback_proposal_preserves_explicit_limit(mesh_project):
    _, _, runtime, project, _ = mesh_project
    assert project.mesh.add_repeaters(max_rounds=None, max_repeaters=0,
                                     geo_base_url='http://features.test')['valid']
    proposal = project.mesh.propose_link('a:d0:i0', 'root:d0:i0', max_repeaters=0,
        hard_limit=5, geo_base_url='http://features.test')
    assert proposal['can_apply'], proposal
    assert project.mesh.apply_proposal(proposal['proposal_id'])['valid']
    engine = runtime.mesh_planners[project.project_id]
    assert engine.final_threshold == 5
    assert engine.to_result_dict()['mesh_network']['quality']['needs_improvement'] == ['a:d0:i0']


def test_exhausted_retries_accept_saved_fallback_after_cold_resume(mesh_project):
    _, _, runtime, project, _ = mesh_project
    first = project.mesh.add_repeaters(max_rounds=2, max_repeaters=0, hard_limit=5,
        retry_configs=[{'max_repeaters': 0, 'corridor_m': 20}], geo_base_url='http://features.test')
    assert first['expansion_status'] == 'paused'
    assert first['result']['mesh_network']['quality']['disconnected']
    worker_disconnect(runtime)
    assert project.activate()['checkpoint_restored']
    final = project.mesh.add_repeaters(max_rounds=None, geo_base_url='http://features.test')
    assert final['valid'], final
    assert final['rounds_completed'] == 2
    network = final['result']['mesh_network']
    assert not network['quality']['disconnected']
    assert network['quality']['needs_improvement'] == ['a:d0:i0', 'b:d0:i0']
    kinds = [step['kind'] for step in network['steps']]
    assert kinds[:4] == ['target_search'] * 4
    assert set(kinds[4:]) == {'fallback_acceptance'}


def test_later_worse_search_does_not_replace_better_saved_fallback(mesh_project, monkeypatch):
    from cisei_lib.planners.mesh.mesh_link_planner import MeshLinkPlanner
    original = MeshLinkPlanner.plan

    async def search(self):
        graph, report = await original(self)
        if self.context['max_repeaters'] == 1:
            for edge in report['planned_edges']:
                edge['metric'] = 4.5
            report['mesh_search']['path_cost'] = sum(edge['metric'] for edge in report['planned_edges'])
            report['mesh_search']['meets_segment_threshold'] = False
        return graph, report

    monkeypatch.setattr(MeshLinkPlanner, 'plan', search)
    _, _, _, project, _ = mesh_project
    report = project.mesh.add_repeaters(max_rounds=None, max_repeaters=0, hard_limit=5,
        retry_configs=[{'max_repeaters': 1}], geo_base_url='http://features.test')
    assert report['valid'], report
    network = report['result']['mesh_network']
    assert not network['quality']['disconnected']
    assert {edge['metric'] for edge in network['quality']['segments_above_target']} == {4}
