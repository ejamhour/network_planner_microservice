"""Opt-in server activation profiling across thread-pool boundaries."""
import pytest
from cisei_lib.project_io.activation_timing import collect_activation_timings, activation_stage
from test_project_storage import storage
from test_project_runtime import runtime_session, worker_disconnect
from test_project_mesh import mesh_project, prepare


def test_repeated_nested_phases_are_aggregated_and_opt_in():
    with collect_activation_timings(True) as report:
        with activation_stage('outer'):
            for _ in range(3):
                with activation_stage('chunk'):
                    pass
    assert [r['stage'] for r in report['stages']] == ['outer','chunk']
    assert report['stages'][1]['calls'] == 3 and report['stages'][1]['depth'] == 1
    with collect_activation_timings(False) as quiet:
        with activation_stage('hidden'):
            pass
    assert quiet == {}


def test_activate_profiles_restoration_without_replanning(mesh_project, monkeypatch):
    from cisei_lib.planners import MeshPlanner
    _, _, runtime, project, _ = mesh_project
    prepare(project)
    worker_disconnect(runtime)
    async def forbidden(*a, **k):
        pytest.fail('Activation must not search for repeaters')
    monkeypatch.setattr(MeshPlanner, 'add_repeaters', forbidden)
    report = project.activate(debug=True)
    assert report['valid'] and not report['reused']
    names = {row['stage'] for row in report['activation_timings']['stages']}
    assert {'Load compiled project','Restore Features cache','Restore planning checkpoint','Restore Mesh construction'} <= names
    assert project.activation_timings is report['activation_timings']
    assert 'activation_timings' not in project.activate(debug=False)
