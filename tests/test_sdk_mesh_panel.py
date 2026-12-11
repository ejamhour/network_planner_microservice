"""Mesh panel dispatches existing SDK operations without implicit planning."""
import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import ipywidgets as widgets

from cisei_planning_sdk_v2.jupyter.panels.mesh import MeshPlanningPanel
from cisei_planning_sdk_v2.jupyter.panels import BasePlanningPanel


def _project():
    project = Mock()
    project.status.return_value = {'valid': True, 'operations': {
        name: {'ready': True, 'requires': []}
        for name in MeshPlanningPanel.operation_names.values()}}
    return project


def test_constructor_is_offline_and_navigation_is_read_only():
    project = _project()
    panel = MeshPlanningPanel(project)
    assert isinstance(panel, BasePlanningPanel)
    panel.tabs.selected_index = 5
    assert project.mock_calls == []
    assert panel.buttons['recover'].disabled


def test_construction_retry_and_candidates_dispatch(monkeypatch):
    import cisei_planning_sdk_v2.jupyter.panels.mesh as module
    project = _project()
    project.mesh.add_repeaters.return_value = {'valid': True}
    project.mesh.build_candidate_edges.return_value = {'valid': True}
    monkeypatch.setattr(module.MeshExpansionView, 'from_project', lambda *a, **k: widgets.HTML('construction'))
    monkeypatch.setattr(module.VisNetworkView, 'from_candidates', lambda *a, **k: widgets.HTML('candidates'))
    panel = MeshPlanningPanel(project)
    asyncio.run(panel.run('construct'))
    assert project.mesh.add_repeaters.call_args.kwargs['corridor_m'] == 1500
    asyncio.run(panel.run('retry'))
    assert project.mesh.add_repeaters.call_args.kwargs['corridor_m'] == 3000
    assert project.mesh.add_repeaters.call_args.kwargs['max_rounds'] == 3
    asyncio.run(panel.run('candidates'))
    project.mesh.build_candidate_edges.assert_called_once_with(preserve_existing=True)
    assert panel.views[3].children
    assert panel.last_error is None


def test_saved_evaluation_does_not_calculate(monkeypatch):
    import cisei_planning_sdk_v2.jupyter.panels.mesh as module
    project = _project()
    monkeypatch.setattr(module, 'PathEvaluationView', lambda source: widgets.HTML('saved'))
    panel = MeshPlanningPanel(project)
    asyncio.run(panel.run('saved_evaluation'))
    project.mesh.evaluate_paths.assert_not_called()
    project.mesh.evaluate_paths.return_value = {'valid': True}
    asyncio.run(panel.run('evaluate'))
    project.mesh.evaluate_paths.assert_called_once_with(
        path_metric='max_load_weighted_path', network_metric='default_network')
    assert panel.last_error is None


def test_failed_action_keeps_previous_view_and_proposal_blocks_mutation():
    project = _project()
    panel = MeshPlanningPanel(project)
    previous = widgets.HTML('previous')
    panel.views[3].children = (previous,)
    project.mesh.build_candidate_edges.side_effect = ValueError('Invalid candidates')
    asyncio.run(panel.run('candidates'))
    assert panel.views[3].children == (previous,)
    assert 'Invalid candidates' in panel.status.value
    assert not panel.busy
    panel.inspector = SimpleNamespace(busy=False, proposal_id='pending', pending_operation=None)
    asyncio.run(panel.run('solve'))
    project.mesh.solve.assert_not_called()
    assert 'proposal' in panel.status.value


def test_metrics_solve_and_recovery_dispatch(monkeypatch):
    import cisei_planning_sdk_v2.jupyter.panels.mesh as module
    project = _project()
    project.mesh.solve.return_value = {'valid': True}
    metrics = Mock(return_value={'valid': True, 'complete': True})
    monkeypatch.setattr(module, 'compute_mesh_metrics', metrics)
    monkeypatch.setattr(module.VisNetworkView, 'from_project', lambda *a, **k: widgets.HTML('solution'))
    monkeypatch.setattr(module.MeshExpansionView, 'from_project', lambda *a, **k: widgets.HTML('recovered'))
    panel = MeshPlanningPanel(project)
    asyncio.run(panel.run('metrics'))
    assert metrics.call_args.kwargs['feature_group'] == 'full'
    assert metrics.call_args.kwargs['batch_size'] == 10
    asyncio.run(panel.run('solve'))
    project.mesh.solve.assert_called_once_with(parent_set_size=1, max_edge_metric=4)
    panel.pending_operation = 'operation-id'
    project.recover_operation.return_value = project.activate.return_value = {'valid': True}
    asyncio.run(panel.run('recover'))
    project.recover_operation.assert_called_once_with('operation-id')
    assert panel.pending_operation is None
    assert panel.last_error is None


def test_readiness_disables_evaluation_after_restoring_construction():
    project = _project()
    project.status.return_value['operations']['mesh.evaluate_paths'] = {
        'ready': False, 'requires': [{'code': 'candidate_graph_missing',
        'message': 'Generate candidates with the requested planner first.'}]}
    panel = MeshPlanningPanel(project)
    assert panel.buttons['evaluate'].disabled
    asyncio.run(panel.run('status'))
    assert panel.buttons['evaluate'].disabled
    assert not panel.buttons['construct'].disabled
    assert 'Generate candidates' in panel.buttons['evaluate'].tooltip
    asyncio.run(panel.run('evaluate'))
    project.mesh.evaluate_paths.assert_not_called()
    assert 'Generate candidates' in panel.status.value
    project.status.return_value['operations']['mesh.evaluate_paths'] = {'ready': True, 'requires': []}
    asyncio.run(panel.run('status'))
    assert not panel.buttons['evaluate'].disabled
