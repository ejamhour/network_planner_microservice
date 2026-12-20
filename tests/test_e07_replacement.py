"""The E07 replacement recipe adds cellular connectivity without rebuilding GE."""
from pathlib import Path
import shutil
import json

import pytest

from cisei_planning_sdk_v2.authoring import prepare_replacement_project
from test_project_runtime import runtime_session
from test_project_storage import storage, sdk_for


def test_replacement_uplink(runtime_session, tmp_path):
    _, api, _ = runtime_session
    sdk = sdk_for(tmp_path / 'client', api)
    projects = Path(__file__).resolve().parents[1] / 'examples_v2/projects'
    source = sdk.workspace / 'projects/v2_e07_agu_resilience'
    source.mkdir(parents=True)
    for name in ('scenario.toml', 'nodes.csv', 'attached_equipment.csv', 'edge_metrics.json', 'failures.toml'):
        shutil.copy(projects / source.name / name, source)
    shutil.copytree(projects / source.name / 'metrics', source / 'metrics')

    def open_graph(folder):
        project = sdk.open_project(folder)
        project.sync()
        assert project.validate()['valid'] and project.build()['valid'] and project.activate()['valid']
        return project

    base = open_graph(source)
    assert base.graph.build_candidate_edges()['counts']['candidate_edges'] == 17
    base.graph.load_edge_metrics()
    assert base.graph.solve(parent_set_size=3, max_edge_metric=4)['valid']
    cases = base.graph.build_link_failure_scenarios()
    before = base.graph.simulate_failures(scenarios=cases, failure_metric='weighted_traffic_loss')
    base.close()
    target = base.workspace_path('projects/v2_e07_agu_replacement')
    report = prepare_replacement_project(base, target, recipe=projects / target.name / 'extension.toml')
    assert report['changed_count'] == 1 and not report['affected_links']
    variant = open_graph(target)
    candidates = variant.graph.build_candidate_edges(preserve_existing=True)['candidate_edges']
    assert len(candidates) == 18
    assert sum(c['kind'] == 'internal' for c in candidates) == 1
    variant.graph.load_edge_metrics(source=base, complete_static_metrics=True)
    assert variant.graph.solve(parent_set_size=3, max_edge_metric=4)['valid']
    result = json.loads((target / 'result.json').read_bytes())
    nodes = {row['node_id']: row for row in result['planned_nodes']}
    assert set(k for k in nodes if k.startswith('AGU-S-P7-001:')) == {'AGU-S-P7-001:d0:i0'}
    ge, lte = '922440330:d0:i0', '922440330:d0:i1'
    assert nodes[lte]['connected'] and nodes[lte]['parent'] is None and nodes[lte]['rank'] == 6
    assert not nodes[ge]['connected'] and nodes[ge]['parent'] == '594216839:d0:i0'
    assert lte in nodes[ge]['alternate_parents']
    after = variant.graph.simulate_failures(scenarios=cases, failure_metric='weighted_traffic_loss')
    assert before['failure_score'] == pytest.approx(17.95665635)
    assert after['failure_score'] == pytest.approx(9.90712074)

    def costs(report):
        return {frozenset((e['src'], e['dst'])): e['metric'] for e in report['links']}

    assert costs(before).items() <= costs(after).items()
    assert costs(after)[frozenset((ge, lte))] == 0
    for index in (0, 3):
        case = after['simulations'][index]
        assert case['network']['rerouted_equipment'] == 8
        assert case['network']['lost_traffic'] == 0
        assert sum(row['destination_interface'] == lte for row in case['equipment_paths']) == 8
    variant.close()
