"""Contingencies use retained links and never change the saved tree."""
from copy import deepcopy

import pytest

from app.project_runtime.failure_paths import evaluate_failures
from test_project_storage import storage
from test_project_runtime import runtime_session
from test_project_mesh import mesh_project, prepare


def contingency(failed, *, alternate=True):
    def row(node, parent, rank, others=()):
        return dict(node_id=node, device_id=node.split(':')[0], parent=parent, rank=rank,
                    connected=parent is None, alternate_parents=list(others), tech='test')

    nodes = [row('tower', None, 0), row('gateway:cell', None, 3),
             row('gateway:ge', 'tower', 1, ['gateway:cell'] if alternate else []),
             row('leaf', 'gateway:ge', 2)]
    edges = [dict(src='gateway:ge', dst='tower', metric=1),
             dict(src='leaf', dst='gateway:ge', metric=2)]
    saved = dict(planned_nodes=nodes, planned_edges=edges, metric_edges=[
        dict(src='gateway:ge', dst='gateway:cell', metric=0),
        dict(src='leaf', dst='tower', metric=1)])
    equipment = [dict(device_id=d, equipment_type='DA', equipment_id=d, traffic_units=u)
                 for d, u in [('gateway', 4), ('leaf', 2), ('unserved', 1)]]
    before = deepcopy(saved)
    answer = evaluate_failures(saved, equipment, failed_links=failed,
                               path_metric='max_load_weighted_path', network_metric='max_path_network')
    assert saved == before
    return answer


def test_surviving_internal_parent_and_interface_switch():
    assert contingency([])['network_evaluation']['network_score'] == 6
    report = contingency([('tower', 'gateway:ge'), ('gateway:ge', 'tower')])
    assert len(report['failed_links']) == 1
    assert report['impact_counts'] == {'rerouted': 2, 'previously unserved': 1}
    assert report['impacts'][0]['surviving_path'] == ['gateway:ge', 'gateway:cell']
    assert report['impacts'][1]['surviving_path'] == ['leaf', 'gateway:ge', 'gateway:cell']
    assert report['network_evaluation']['network_score'] == 4
    assert {link['source']: link['load'] for link in report['network_evaluation']['link_rows']} == {'leaf': 2, 'gateway:ge': 6}


def test_unselected_candidates_do_not_restore_connectivity():
    report = contingency([('gateway:ge', 'tower')], alternate=False)
    assert report['impacts'][0]['surviving_path'] == ['gateway:cell']
    assert report['impacts'][1]['status'] == 'disconnected'
    report = contingency([('gateway:ge', 'tower'), ('gateway:cell', 'gateway:ge')])
    assert report['impacts'][1]['status'] == 'disconnected'
    with pytest.raises(ValueError, match='retained'):
        contingency([('leaf', 'tower')])


def test_read_only_failure_api(mesh_project):
    from cisei_planning_sdk_v2.ui import PathEvaluationView
    _, _, runtime, project, _ = mesh_project
    costs = prepare(project)
    runtime.project_equipment = [dict(equipment_id=n, equipment_type='DA',
                                      device_id=n+':d0', traffic_units=2) for n in ('a', 'b')]
    mesh = project.mesh
    assert mesh.compute_metrics(edge_metrics=costs)['complete']
    assert mesh.solve()['valid']
    assert project.status()['operations']['mesh.paths_with_failures']['ready']
    baseline = mesh.evaluate_paths()
    before = (project.path/'result.json').read_bytes()
    solution = mesh.get_solution()
    assert mesh.paths_with_failures(failed_links=[])['network_evaluation'] == baseline['network_evaluation']
    links = {(row['node_id'], row['parent']) for row in solution['planned_nodes'] if row['parent']}
    report = mesh.paths_with_failures(failed_links=links)
    assert report['valid'], report
    assert report['impact_counts'] == {'disconnected': 2}
    assert report['network_evaluation']['network_score'] is None
    assert 'Surviving path' in PathEvaluationView(report).to_html()
    assert not mesh.paths_with_failures(failed_links=[('unknown', 'other')])['valid']
    assert mesh.get_solution()['planned_nodes'] == solution['planned_nodes']
    assert (project.path/'result.json').read_bytes() == before


@pytest.mark.parametrize("kind", ["graph", "cell"])
def test_no_inventory_reports_devices(runtime_session, tmp_path, kind):
    from test_project_storage import sdk_for
    from test_project_runtime import graph_project
    from test_project_graph import costs
    from test_placement_output import make_project

    _, api, _ = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    if kind == "cell":
        project, _ = make_project(sdk)
        assert project.cell.tune_sectors()["valid"]
    else:
        project = graph_project(sdk, "graph")
        project.activate()
        project.graph.build_candidate_edges()
    planner = getattr(project, kind)
    assert planner.compute_metrics(edge_metrics=costs(planner.get_candidate_edges()))["complete"]
    solution = planner.solve()
    scenarios = planner.build_failure_scenarios()
    batch = planner.simulate_failures(scenarios=scenarios[:1], path_metric="hop_count_path")
    assert batch["valid"] and batch["inventory_kind"] == "devices"
    assert len(batch["simulations"]) == 1
    edge = solution["planned_edges"][0]
    report = planner.paths_with_failures(failed_links=[(edge["src"], edge["dst"])],
                                         path_metric="hop_count_path")
    assert report["valid"], report
    assert report["impacts"] and all(row["equipment_id"] is None for row in report["impacts"])
    assert planner.get_solution()["planned_nodes"] == solution["planned_nodes"]
