"""Exercise the panel's orchestration without remote planning or user data."""
import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from cisei_planning_sdk_v2.jupyter import cell_panel as ui


class Cell:
    def __init__(self, project): self.project = project
    def build_candidate_edges(self, **kw):
        self.project.calls.append(('build', kw)); self.project.graph = True
        self.project.complete = self.project.solved = False
        return {'valid': True}
    def remove_sector_orientations(self):
        self.project.calls.append(('reset', {})); self.project.complete = self.project.solved = False
        return {'valid': True}
    def apply_sector_orientations(self, **kw):
        self.build_candidate_edges(**kw); self.project.calls.append(('tune', kw))
        return {'valid': True, 'rotation': []}
    def get_candidate_edges(self): return {'valid': True, 'candidate_edges': []}
    def compute_metrics(self, **kw):
        self.project.calls.append(('metrics', kw))
        self.project.complete = not self.project.partial
        return self.get_metrics()
    def get_metrics(self): return {'valid': True, 'complete': self.project.complete, 'metrics': []}
    def solve(self, **kw):
        self.project.calls.append(('solve', kw)); self.project.solved = True
        return {'valid': True}
    def get_solution(self): return {'valid': True}


class Project:
    def __init__(self, path):
        self.path = path; self.graph = self.complete = self.solved = self.partial = False
        self.calls = []; self.cell = Cell(self)
    def status(self, **kw):
        return {'operations': {'cell.get_candidate_edges': {'ready': self.graph},
                               'cell.get_metrics': {'ready': self.graph},
                               'cell.get_solution': {'ready': self.solved}}}
    def close(self): self.calls.append(('close', {}))
    def activate(self): return {'valid': True}
    def recover_operation(self, op): self.calls.append(('recover', op)); return {'valid': True}


@pytest.fixture
def panel(tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(ui, 'display', lambda view: shown.append(view))
    monkeypatch.setattr(ui, 'show_cell_candidates', lambda *a, **kw: 'candidate-view')
    monkeypatch.setattr(ui.CellPlanningPanel, '_show_costs', lambda *a, **kw: shown.append('cost-update'))
    monkeypatch.setattr(ui, 'show_cell_solution', lambda *a, **kw: 'solution-view')
    control = ui.CellPlanningPanel(workspace=tmp_path)
    monkeypatch.setattr(control, '_render', lambda index, view: shown.append(view))
    project = Project(tmp_path / 'panel')
    monkeypatch.setattr(control, '_prepare_project', lambda: project)
    return control, project, shown


def run(panel, action): asyncio.run(panel.run(action))


def test_construction_navigation_and_readiness_make_no_calls(panel):
    control, project, _ = panel
    assert project.calls == []
    assert control.buttons['solve'].disabled
    control.tabs.selected_index = 4
    assert project.calls == []
    assert control.settings.selected_index is None
    assert '<details>' in control.help[4].value


def test_flow_replaces_outputs_and_invalidates_downstream(panel):
    control, project, shown = panel
    run(control, 'open'); run(control, 'candidates')
    assert not control.buttons['metrics'].disabled and control.buttons['solve'].disabled
    run(control, 'metrics'); assert not control.buttons['solve'].disabled
    run(control, 'solve'); assert project.calls[-1] == ('solve', {'parent_set_size': 2})
    before = list(project.calls)
    control.tabs.selected_index = 1; control.tabs.selected_index = 4
    assert project.calls == before
    run(control, 'tune')
    assert control.metrics is None and control.solution is None
    assert control.buttons['solve'].disabled
    assert 'outdated' in control.tabs.get_title(4)
    assert shown.count('candidate-view') == 2


def test_partial_costs_do_not_enable_solve(panel):
    control, project, _ = panel
    project.partial = True
    for action in ('open', 'candidates', 'metrics'): run(control, action)
    assert control.buttons['solve'].disabled
    assert 'Partial' in control.badges[3].value
    run(control, 'solve'); assert not any(name == 'solve' for name, _ in project.calls)


def test_bad_settings_fail_before_mutating_server_and_are_escaped(panel):
    control, project, _ = panel
    run(control, 'open'); control.distance.value = '<invalid>'
    run(control, 'candidates')
    assert control.last_error is not None and project.calls == []
    assert '<invalid>' not in control.status.value
    assert '&lt;invalid&gt;' in control.status.value
    assert not control.busy


def test_changed_filters_block_stale_costs_and_reset_uses_requested_filters(panel):
    control, project, _ = panel
    for action in ('open', 'candidates', 'metrics', 'solve'): run(control, action)
    control.distance.value = '10000'
    assert control.buttons['metrics'].disabled and control.buttons['solve'].disabled
    run(control, 'reset')
    assert project.calls[-2][0] == 'reset'
    assert project.calls[-1] == ('build', dict(sector_aware=True, limit_m=10000.0, degree=None))
    assert not control.buttons['metrics'].disabled
    assert control.buttons['solve'].disabled


def test_reopen_restores_views_without_recomputation(panel):
    control, project, shown = panel
    project.graph = project.complete = project.solved = True
    run(control, 'open')
    assert project.calls == []
    assert shown == ['candidate-view', 'cost-update', 'solution-view']
    assert not control.buttons['solve'].disabled
    run(control, 'close')
    assert control.project is None and not control.buttons['open'].disabled
    assert shown[-1] == 'solution-view'  # Display snapshot remains.


def test_delivery_failure_offers_recovery_without_repeating_calculation(panel, monkeypatch):
    from cisei_planning_sdk_v2 import OutputDeliveryError
    control, project, _ = panel
    run(control, 'open'); run(control, 'candidates')
    def fail(**kw): raise OutputDeliveryError('op-1', None, 'disk failure')
    monkeypatch.setattr(project.cell, 'compute_metrics', fail)
    run(control, 'metrics')
    assert control.pending_operation == 'op-1'
    assert not control.buttons['recover'].disabled and control.buttons['close'].disabled
    run(control, 'recover')
    assert ('recover', 'op-1') in project.calls
    assert control.pending_operation is None


def test_prepare_project_reuses_original_folder_identity_and_outputs(panel, tmp_path, monkeypatch):
    control, project, _ = panel
    monkeypatch.delattr(control, '_prepare_project')
    assert control.project_name == 'v2_example_1_lte_planning'
    source = tmp_path / 'projects' / control.project_name
    source.mkdir(parents=True)
    for name, value in [('scenario.toml', '[files]'), ('.session.json', 'existing identity'), ('result.json', 'saved result')]:
        (source / name).write_text(value)
    before = {p.name: p.read_bytes() for p in source.iterdir()}
    monkeypatch.setattr(ui, '_example_client', lambda *a: (SimpleNamespace(workspace=tmp_path), source))
    opened = []
    monkeypatch.setattr(ui, '_open_local_project', lambda client, folder: opened.append(folder) or project)
    project.sync = project.validate = project.build = lambda: {'valid': True}
    project.status = lambda **kw: {'operations': {'restore': {'ready': False}, 'activate': {'ready': True}}}
    assert control._prepare_project() is project
    assert control._prepare_project() is project
    assert opened == [source]
    assert {p.name: p.read_bytes() for p in source.iterdir()} == before
    assert list(source.parent.iterdir()) == [source]


def test_background_action_keeps_navigation_responsive_and_serializes_buttons(panel, monkeypatch):
    import time
    control, project, _ = panel
    run(control, 'open'); run(control, 'candidates')
    original = project.cell.compute_metrics
    def slow(**kw):
        time.sleep(.1)
        return original(**kw)
    monkeypatch.setattr(project.cell, 'compute_metrics', slow)
    async def exercise():
        control._click('metrics')
        await asyncio.sleep(.02)
        assert control.busy and all(button.disabled for button in control.buttons.values())
        control.tabs.selected_index = 1
        assert control.tabs.selected_index == 1
        await control.task
    asyncio.run(exercise())
    assert not control.busy and not control.buttons['solve'].disabled


def test_failed_open_can_retry_or_close_partial_identity(panel, monkeypatch):
    control, project, _ = panel
    def fail():
        control.project = project
        raise ValueError('Input validation failed')
    monkeypatch.setattr(control, '_prepare_project', fail)
    run(control, 'open')
    assert not control.buttons['open'].disabled
    assert not control.buttons['close'].disabled
    assert control.buttons['candidates'].disabled
    monkeypatch.setattr(control, '_prepare_project', lambda: project)
    run(control, 'open')
    assert control._opened and not control.buttons['candidates'].disabled


def test_supplied_project_uses_opening_cell_handle_and_hides_open(tmp_path, monkeypatch):
    project = Project(tmp_path)
    control = ui.CellPlanningPanel(project)
    assert control.project is project
    assert project.calls == []
    assert control.buttons['open'] not in control.widget.children[1].children
    assert control.buttons['open'].disabled
    assert not control.buttons['candidates'].disabled
    asyncio.run(control.load_saved_results())
    assert project.calls == []
    run(control, 'close')
    assert control.buttons['open'].disabled
    with pytest.raises(ValueError, match='opening cell'):
        asyncio.run(control.load_saved_results())


def test_panel_costs_recreate_owned_graph_without_global_display_updates(monkeypatch):
    from copy import deepcopy
    from cisei_planning_sdk_v2.jupyter import cell
    candidates = dict(valid=True, project_id='shared', input_revision=1, input_hash='inputs',
                      rpl_nodes=[dict(node_id='sector'), dict(node_id='client')],
                      candidate_edges=[dict(src='sector', dst='client')])
    report = dict(valid=True, project_id='shared', input_revision=1, input_hash='inputs',
                  complete=True, metrics=[dict(src='client', dst='sector', metric=0.0)])
    other = cell.show_cell_candidates(candidates)
    other._displayed = True
    monkeypatch.setattr(cell, 'update_display', lambda *a, **kw: pytest.fail('Must not update another notebook display'))
    control = ui.CellPlanningPanel()
    control.candidates = candidates
    before = deepcopy(candidates)
    captured = []
    real_render = control._render
    def render(index, view):
        captured.append(view)
        real_render(index, view)
    monkeypatch.setattr(control, '_render', render)
    control._show_costs(report, 3)
    first = control.views[1].children[0]
    assert captured[0]._payload['network']['metrics'] == report['metrics']
    assert control.views[3].children[0].value == first.value
    assert other._payload['network']['metrics'] == []
    assert cell._candidate_views['shared'] is other
    report['metrics'][0]['metric'] = 7
    control._show_costs(report, 3)
    assert control.views[1].children[0] is not first
    assert captured[-1]._payload['network']['metrics'][0]['metric'] == 7
    assert captured[0]._payload['network']['metrics'][0]['metric'] == 0
    assert candidates == before
    control.candidate_step = 2
    control._show_costs(report, 3)
    assert control.views[2].children
    report['input_hash'] = 'stale'
    with pytest.raises(ValueError, match='different project inputs'):
        control._show_costs(report, 3)


def test_summary_records_submitted_arguments_and_preserves_success_on_failure(panel, monkeypatch):
    from copy import deepcopy
    control, project, _ = panel
    assert 'No successful action' in control.run_summary.value
    run(control, 'open')
    control.distance.value = '5000'
    run(control, 'candidates')
    assert control.last_success['arguments'] == dict(sector_aware=True, limit_m=5000.0, degree=None)
    run(control, 'metrics'); run(control, 'solve')
    success = deepcopy(control.last_success)
    assert success['arguments'] == {'parent_set_size': 2, 'initial_edge_threshold': 2.0}
    assert 'Solution: <strong>Current' in control.run_summary.value
    control.parent_count.value = 3
    assert control.last_success == success
    assert 'Solution: <strong>Outdated' in control.run_summary.value
    def fail(**kw): raise ValueError('<failed>')
    monkeypatch.setattr(project.cell, 'solve', fail)
    run(control, 'solve')
    assert control.last_success == success
    assert 'Solution: <strong>Outdated' in control.run_summary.value
    calls = list(project.calls)
    control.tabs.selected_index = 2
    assert project.calls == calls and control.last_success == success
    control.distance.value = '7000'
    assert control.result_records[1]['arguments']['limit_m'] == 5000
    assert control.result_records[4]['arguments']['parent_set_size'] == 2


def test_summary_identifies_partial_and_retrieved_results(panel):
    control, project, _ = panel
    project.graph = project.solved = True
    run(control, 'open')
    assert control.result_records[4]['saved']
    assert control.result_records[4]['arguments'] == {}
    assert 'Metrics: <strong>Partial (saved)' in control.run_summary.value
    assert 'Solution: <strong>Current (saved)' in control.run_summary.value
    project.partial = True
    run(control, 'metrics')
    assert control.last_success['partial']
    assert 'Metrics: <strong>Partial' in control.run_summary.value
    assert 'Solution: <strong>Outdated' in control.run_summary.value
    asyncio.run(control.load_saved_results())
    assert 'original computation arguments are unavailable' in control.run_summary.value
    run(control, 'close')
    assert 'Metrics: <strong>Outdated' in control.run_summary.value


def test_simulation_panel_restores_shared_results_without_computation(tmp_path, monkeypatch):
    project = Project(tmp_path / 'v2_example_2_lte_simulation')
    project.graph = project.complete = project.solved = True
    monkeypatch.setattr(ui, 'show_cell_candidates', lambda *a, **kw:'saved-graph')
    monkeypatch.setattr(ui, 'show_cell_solution', lambda *a, **kw:'saved-solution')
    control=ui.CellPlanningPanel(project, feature_group='terrain_propagation',batch_size=20,
        geo_timeout=300,degree=3,parent_set_size=2,allow_tuning=False)
    monkeypatch.setattr(control, '_show_costs',lambda *a:None)
    asyncio.run(control.load_saved_results())
    assert control.project is project and project.calls==[]
    assert control.degree.value=='3' and control.parent_count.value==2
    assert control.metrics['complete'] and control.solution['valid']
    toolbar=control.widget.children[1].children
    assert control.buttons['open'] not in toolbar
    assert control.buttons['tune'] not in toolbar and control.buttons['reset'] not in toolbar
    assert control.buttons['tune'].disabled and control.buttons['reset'].disabled
    assert not control.buttons['solve'].disabled
    control.feature_group.value='full'
    assert control.buttons['solve'].disabled
    assert 'Outdated' in control.run_summary.value


def test_panel_metric_batches_use_configured_group_and_report_progress(panel,monkeypatch):
    control, project, _=panel
    run(control,'open');run(control,'candidates')
    control.feature_group.value='terrain_propagation'
    control.batch_size.value='20';control.geo_timeout.value=300
    calls=[]
    def batch(**kw):
        calls.append(kw)
        project.complete=len(calls)==2
        return dict(valid=True,complete=project.complete,metrics=[],
                    batch={'next_offset':20 if len(calls)==1 else 25,'total_links':25})
    monkeypatch.setattr(project.cell,'compute_metrics',batch)
    run(control,'metrics')
    assert control.last_error is None
    assert [c['batch_offset'] for c in calls]==[0,20]
    assert all(c['feature_group']=='terrain_propagation' and c['geo_timeout']==300 and c['batch_size']==20 for c in calls)
    assert not control.buttons['solve'].disabled
    assert '25/25' in ''.join(o.get('text','') for o in control.outputs[3].outputs)
    assert control.last_success['arguments']['feature_group']=='terrain_propagation'
