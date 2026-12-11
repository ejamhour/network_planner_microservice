"""Exercise actual widget actions over the normal project API and artifacts."""
import json
import pytest
pytest.importorskip('ipywidgets')

from cisei_planning_sdk_v2.jupyter import LinkReplanningControl, open_saved_project
from test_project_storage import storage
from test_project_runtime import runtime_session
from test_project_mesh import mesh_project, prepare


def test_widget_propose_discard_apply_and_pending_recovery(mesh_project):
    _, _, _, project, _ = mesh_project
    prepare(project)
    control = LinkReplanningControl(project, geo_base_url='http://features.test')
    control.select('a:d0:i0', 'p:d0:i0')
    assert 'Confirmed pair: a:d0:i0' in control.selection_status.value
    control.parent.value = 'p:d0:i0'
    assert control.inspector.link.value == ('a:d0:i0', 'p:d0:i0')
    assert not control.buttons['Propose'].disabled
    control.parent.value = 'not-a-parent'
    assert 'Parent not accepted' in control.selection_status.value
    assert control.buttons['Propose'].disabled and control.inspector.inspect.disabled
    control.source.value = 'a:d0'
    assert 'Node not accepted' in control.selection_status.value
    assert control.inspector.link.value is None
    control.select('a:d0:i0', 'p:d0:i0')
    assert '18 candidate poles' in control.budget.value
    control.change_config(sector_poles=4)
    assert '24 candidate poles' in control.budget.value
    before = (project.path / 'outputs/mesh_preparation.json').read_bytes()
    assert control.inspector.link.value == ('a:d0:i0', 'p:d0:i0')
    assert not control.inspector.inspect.disabled
    geometry = control.inspector.link_resolver(*control.inspector.link.value)
    assert geometry['valid'] and geometry['link']['freq_mhz'] > 0
    assert geometry['link']['tx'] != geometry['link']['rx']
    assert project.mesh.get_proposal()['state'] != 'awaiting_decision'
    assert (project.path / 'outputs/mesh_preparation.json').read_bytes() == before
    control.propose()
    assert control.proposal_id
    assert (project.path / 'outputs/mesh_preparation.json').read_bytes() == before
    assert control.last_view._payload['network']['nodes']
    assert len(control.last_view._payload['network']['nodes']) == 2
    assert open_saved_project(project._client, project.path) is project
    restored = LinkReplanningControl(project)
    assert restored.proposal_id == control.proposal_id
    assert restored.buttons['Propose'].disabled
    restored.discard()
    assert (project.path / 'outputs/mesh_preparation.json').read_bytes() == before
    control.refresh()
    control.change_config(hard_limit=5, max_repeaters=0)
    control.select('a:d0:i0', 'root:d0:i0')
    control.propose()
    control.apply()
    assert not control.proposal_id
    assert control.network_view.value
    assert 'Applied.' in control.status.value
    assert project.mesh.get_proposal()['state'] == 'applied'
    latest = json.loads((project.path / 'outputs/mesh_preparation.json').read_bytes())
    rows = latest['mesh_network']['latest_network']['planned_nodes']
    assert next(row for row in rows if row['node_id'] == 'a:d0:i0')['parent'] == 'root:d0:i0'


def test_invalid_selection_and_server_validation_are_visible(mesh_project):
    _, _, _, project, _ = mesh_project
    prepare(project)
    control = LinkReplanningControl(project)
    with pytest.raises(ValueError, match='eligible source'):
        control.select('missing')
    control.select('a:d0:i0', 'p:d0:i0')
    control.change_config(segment_threshold=10, hard_limit=2)
    control._click(control.propose)
    assert control.last_error is None
    assert control.last_report['valid'] is False
    assert not control.proposal_id
    assert 'server search failed' in control.status.value
    assert 'Set the hard limit to at least the quality target.' in control.status.value


def test_parent_order_and_effective_pole_settings(mesh_project):
    _, _, _, project, _ = mesh_project
    prepare(project)
    metadata = project.mesh.search_options()
    assert metadata['defaults']['sector_exclusions'] == []
    rows = project.mesh.path_options('a:d0:i0')
    assert rows == sorted(rows, key=lambda row: (row['rank'], row['node_id']))
    control = LinkReplanningControl(project)
    control.change_config(sector_count=8, sector_exclusions=[0, 3], sector_poles=5, sector_bands=4)
    assert '30 candidate poles' in control.budget.value


def test_search_defaults_keep_their_fingerprint_after_checkpoint_validation():
    from cisei_lib.planners.mesh.options import MeshNetworkOptions
    from app.project_runtime.execution import _fingerprint
    values = MeshNetworkOptions().model_dump()
    assert _fingerprint(values) == _fingerprint(MeshNetworkOptions.model_validate(values).model_dump())


def test_unavailable_proposal_leaves_network_and_controls_ready(mesh_project):
    _, _, _, project, _ = mesh_project
    prepare(project)
    control = LinkReplanningControl(project, geo_base_url='http://features.test')
    control.select('a:d0:i0', 'root:d0:i0')
    control.change_config(max_repeaters=0, segment_threshold=1, hard_limit=1)
    before = (project.path / 'outputs/mesh_preparation.json').read_bytes()
    control._click(control.propose)
    assert control.last_error is None
    assert not control.proposal_id and not control.pending_operation
    assert 'No acceptable proposal' in control.status.value
    assert control.last_view and control.link_view.value
    assert control.buttons['Apply'].disabled
    assert not control.controls['hard_limit'].disabled
    assert control.parent_ids[control.parent.value] == 'root:d0:i0'
    control.controls['hard_limit'].value = 5
    assert control.config['hard_limit'] == 5
    control._click(control.propose)
    assert control.last_error is None and control.proposal_id
    assert (project.path / 'outputs/mesh_preparation.json').read_bytes() == before


def test_failed_delivery_recovers_without_second_search(mesh_project, monkeypatch):
    _, _, runtime, project, _ = mesh_project
    from cisei_lib.planners import MeshPlanner
    prepare(project)
    control = LinkReplanningControl(project, geo_base_url='http://features.test')
    control.select('a:d0:i0', 'p:d0:i0')
    original_search = MeshPlanner.improve_path
    calls = []
    async def search(*args, **kwargs):
        calls.append(True)
        return await original_search(*args, **kwargs)
    monkeypatch.setattr(MeshPlanner, 'improve_path', search)
    original_download = project._outputs._download
    def fail_once(*args, **kwargs):
        raise OSError('simulated local disk failure')
    monkeypatch.setattr(project._outputs, '_download', fail_once)
    control._click(control.propose)
    assert control.last_error is not None and control.pending_operation
    assert 'Refresh / recover' in control.status.value
    assert 'simulated local disk failure' not in control.status.value
    assert control.buttons['Propose'].disabled
    monkeypatch.setattr(project._outputs, '_download', original_download)
    control._click(control.recover)
    assert control.last_error is None and control.proposal_id
    assert len(calls) == 1


def test_selection_starts_empty_and_source_does_not_choose_parent(mesh_project):
    _, _, _, project, _ = mesh_project
    prepare(project)
    control = LinkReplanningControl(project)
    assert control.source.value == control.parent.value == ''
    assert control.planned_link.value is None
    assert control.inspector.link.value is None
    assert control.buttons['Propose'].disabled and control.inspector.inspect.disabled
    assert 'No link selected' in control.selection_status.value
    control.source.value = 'a:d0:i0'
    assert control.parent.value == ''
    assert control.inspector.link.value is None
    assert 'Choose a Parent' in control.selection_status.value
    assert control.buttons['Propose'].disabled


def test_planned_link_selection_and_parent_distance_order(mesh_project):
    _, _, _, project, _ = mesh_project
    prepare(project)
    control = LinkReplanningControl(project)
    # Saved topology coordinates determine presentation order; the server still
    # owns eligibility. Deliberately make the higher-rank parent nearer.
    control._saved_nodes = {
        'a:d0:i0': {'x': 0., 'y': 0.},
        'p:d0:i0': {'x': 3., 'y': 4.},
        'root:d0:i0': {'x': 100., 'y': 0.},
    }
    control._saved_planned['a:d0:i0'] = {'parent': 'p:d0:i0', 'alternate_parents': ['root:d0:i0']}
    control.source.value = 'a:d0:i0'
    labels = list(control.parent_ids)
    assert control.parent_ids[labels[0]] == 'p:d0:i0'
    assert '5 m' in labels[0] and 'preferred parent' in labels[0]
    assert any('secondary parent' in label for label in labels)
    control.planned_link.options = [('Choose', None), ('Existing link', ('a:d0:i0', 'p:d0:i0'))]
    control.planned_link.value = ('a:d0:i0', 'p:d0:i0')
    assert control.inspector.link.value == ('a:d0:i0', 'p:d0:i0')
    assert 'Confirmed pair' in control.selection_status.value


def test_selection_refreshes_graph_without_inspection_or_search(mesh_project):
    _, _, _, project, _ = mesh_project
    prepare(project)
    control = LinkReplanningControl(project)
    before = (project.path / 'outputs/mesh_preparation.json').read_bytes()
    control.select('a:d0:i0', 'p:d0:i0')
    assert control._displayed_pair == ('a:d0:i0', 'p:d0:i0')
    assert 'focus_pair' in control.network_view.value
    selected_graph = control.network_view.value
    control.select('a:d0:i0', 'root:d0:i0')
    assert control._displayed_pair == ('a:d0:i0', 'root:d0:i0')
    assert control.network_view.value != selected_graph
    control.show_network()
    assert control._displayed_pair == ('a:d0:i0', 'root:d0:i0')
    control.parent.value = ''
    assert control._displayed_pair is None
    assert 'Select a confirmed' in control.network_view.value
    assert (project.path / 'outputs/mesh_preparation.json').read_bytes() == before
    assert project.mesh.get_proposal()['state'] != 'awaiting_decision'


def test_old_unsuccessful_proposal_is_not_the_selected_network(mesh_project):
    _, _, _, project, _ = mesh_project
    prepare(project)
    control = LinkReplanningControl(project)
    control.select('a:d0:i0', 'root:d0:i0')
    control.change_config(max_repeaters=0, segment_threshold=1, hard_limit=1)
    control.propose()
    assert control.proposal_id is None
    assert control.link_view.value
    assert control.proposal_view.selected_index is None
    assert 'Previous unsuccessful search' in control.proposal_view.get_title(0)
    control.select('a:d0:i0', 'p:d0:i0')
    assert control._displayed_pair == ('a:d0:i0', 'p:d0:i0')
    assert control.proposal_view.selected_index is None
    children = list(control.widget.children)
    assert children.index(control.network_view) < children.index(control.proposal_view)
