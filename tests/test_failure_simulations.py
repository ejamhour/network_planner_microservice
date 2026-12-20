"""Batch reports share one baseline and account for individual equipment."""
import json
from copy import deepcopy

from app.project_runtime.failure_simulations import _inventory, build_failure_scenarios, simulate_failures
from cisei_lib.planners import GraphPlanner
from cisei_planning_sdk_v2.ui import FailureSimulationView
from test_project_storage import storage
from test_project_runtime import runtime_session
from test_project_mesh import mesh_project, prepare


def test_shared_device_and_simultaneous_loss():
    def node(name, parent=None, alternatives=()):
        return dict(node_id=name, device_id=name.split(':')[0], connected=parent is None,
                    parent=parent, rank=0 if parent is None else 1, alternate_parents=list(alternatives))
    result = dict(planned_nodes=[node('a'), node('b'), node('r', 'a', ['b']), node('x', 'r')],
                  planned_edges=[dict(src='r', dst='a', metric=1), dict(src='x', dst='r', metric=1)],
                  metric_edges=[dict(src='r', dst='b', metric=3)])
    equipment = [dict(equipment_id=str(i), device_id=d, equipment_type='DA', traffic_units=t)
                 for i, (d, t) in enumerate([('x', 2), ('x', 3), ('r', 1), ('offline', 9)])]
    graph, _ = GraphPlanner._saved_parent_graph(result)
    links = _inventory(result, graph)
    assert len(build_failure_scenarios(links, 2, False)) == 3
    backup = [('b', 'r')]
    primary = [('r', 'a')]
    before = deepcopy(result)
    report = simulate_failures(result, equipment, graph, links,
        [backup, primary, primary+backup, [], primary+backup+[('x','r')]],
        'hop_count_path', 'default_network')
    assert all(case['normalized_weight'] == 0.2 for case in report['simulations'])
    for factor in (1, 10):
        study = simulate_failures(result, equipment, graph, links,
            [dict(links=backup, weight=factor), dict(links=primary+backup, weight=3*factor),
             dict(links=primary+backup, weight=0)], 'hop_count_path', 'default_network')
        assert [c['weight_percent'] for c in study['simulations']] == [25, 75, 0]
        assert study['failure_score'] == 75
        outage = study['simulations'][1]
        assert outage['disconnected_by_type'] == {'DA': 3}
        assert outage['lost_traffic_pct'] == 100 and outage['score_change_pct'] is None
        assert study['weighted_averages'] == dict(disconnected_equipment=2.25, lost_traffic=4.5)
    custom = simulate_failures(result, equipment, graph, links, [backup, primary, primary+backup],
        'hop_count_path', 'default_network', 'version = 1\nresult = "metric"\n[expressions]\nmetric = "max(lost_traffic) / baseline_traffic"')
    assert custom['failure_score'] == 1
    assert result == before
    base = report['baseline']
    assert base['network']['maximum_weighted_load'] == 6
    assert base['network']['total_traffic'] == 15
    assert base['network']['served_traffic'] == 6
    unused, switched, outage, reset, triple = report['simulations']
    assert unused['equipment_paths'] == base['equipment_paths']
    assert switched['network']['maximum_weighted_load'] == 18
    assert switched['network']['rerouted_equipment'] == 3
    assert switched['equipment_paths'][0]['path_score'] == 2
    assert switched['equipment_paths'][0]['path'] == switched['equipment_paths'][1]['path']
    assert outage['network']['lost_traffic'] == 6
    assert outage['network']['disconnected_equipment'] == 3
    assert outage['network']['network_score'] is None
    assert reset['network'] == base['network']
    assert all(row['status'] == 'failed' for row in triple['link_loads'])
    assert all(row['traffic_units'] == 0 for row in triple['link_loads'])


def test_internal_link_generation():
    links = [dict(src='a', dst='b', kind='internal'), dict(src='b', dst='c', kind='rf')]
    assert build_failure_scenarios(links, 1, False) == [(('b', 'c'),)]
    assert len(build_failure_scenarios(links, 2, True)) == 1
    assert not build_failure_scenarios(links, 2, False)


def test_mesh_batch_persistence(mesh_project):
    _, _, runtime, project, _ = mesh_project
    costs = prepare(project)
    runtime.project_equipment = [dict(equipment_id=n, equipment_type='DA',
                                      device_id=n+':d0', traffic_units=2) for n in ('a', 'b')]
    mesh = project.mesh
    assert mesh.compute_metrics(edge_metrics=costs)['complete']
    assert mesh.solve(parent_set_size=2)['valid']
    before = (project.path/'result.json').read_bytes()
    for generate in (mesh.build_link_failure_scenarios, mesh.build_interface_failure_scenarios,
                     mesh.build_device_failure_scenarios):
        groups = generate()
        assert groups
        study = mesh.simulate_failures(scenarios=groups)
        assert study['valid'], study
        assert study['simulations'][0]['name'] == groups[0]['name']
    scenarios = mesh.build_failure_scenarios()
    assert scenarios
    report = mesh.simulate_failures(scenarios=scenarios)
    assert report['valid'], report
    assert len(report['simulations']) == len(scenarios)
    for case, failed in zip(report['simulations'], scenarios):
        single = mesh.paths_with_failures(failed_links=failed)
        assert case['network']['network_score'] == single['network_evaluation']['network_score']
    path = project.path/'failure_simulations.json'
    assert json.loads(path.read_bytes()) == report
    html = FailureSimulationView(path).to_html()
    assert 'Baseline route' in html and 'Failure score' in html and 'Disconnected by type' in html
    assert 'Normalized weight (%)' not in html and 'Peak load' not in html
    assert not mesh.simulate_failures(scenarios=scenarios, failure_metric='missing_metric')['valid']
    assert not mesh.simulate_failures(scenarios=[[('bad', 'unknown')]])['valid']
    assert json.loads(path.read_bytes()) == report
    assert (project.path/'result.json').read_bytes() == before


def test_failure_file(tmp_path):
    import pytest
    from cisei_lib.project_io.failure_inputs import read_failures
    path = tmp_path / 'failures.toml'
    row = '[[scenarios]]\nname="mixed"\ninterfaces=["a"]\ndevices=["b"]\n'
    path.write_text(row)
    assert read_failures(path)[0]['interfaces'] == ['a']
    assert read_failures(path)[0]['weight'] == 1
    path.write_text(row + 'weight=2.5')
    assert read_failures(path)[0]['weight'] == 2.5
    for invalid in (row + 'weight=-1', row + 'weight=nan', row + 'weight=0', row + row, row + 'probability=0.5', '[[scenarios]]\nname="empty"'):
        path.write_text(invalid)
        with pytest.raises(ValueError):
            read_failures(path)
