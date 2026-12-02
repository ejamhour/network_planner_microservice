"""Candidate costs update the notebook graph without API or planning calls."""
from copy import deepcopy
import pytest

from cisei_planning_sdk_v2.jupyter import cell


@pytest.fixture(autouse=True)
def clear_views():
    cell._candidate_views.clear()
    yield
    cell._candidate_views.clear()


def candidates(project='p'):
    return dict(valid=True, project_id=project, input_revision=1, input_hash='inputs',
                rpl_nodes=[dict(node_id='sector'), dict(node_id='client')],
                candidate_edges=[dict(src='sector', dst='client')])


def metrics(project='p', complete=True):
    return dict(valid=True, project_id=project, input_revision=1, input_hash='inputs',
                complete=complete, metrics=[dict(src='client', dst='sector', metric=0.0, distance_m=100)])


def test_metric_report_updates_existing_display_without_mutating_input(monkeypatch, capsys):
    report = candidates()
    before = deepcopy(report)
    view = cell.show_cell_candidates(report)
    assert view._payload['network']['metrics'] == []
    updates = []
    monkeypatch.setattr(cell, 'update_display', lambda content, **kw: updates.append(kw))
    view._displayed = True
    cell.show_cell_metrics(metrics())
    assert updates == [dict(raw=True, display_id=view._display_id)]
    assert view._payload['network']['metrics'][0]['metric'] == 0.0
    assert report == before
    assert 'Candidate graph updated' in capsys.readouterr().out
    html = view.to_html()
    assert "make('summary','Metrics',section)" in html
    assert 'section.open' not in html
    assert 'Metrics are not available for this link' in html


def test_partial_metrics_and_repeat_display_preserve_costs():
    view = cell.show_cell_candidates(candidates())
    assert cell.show_cell_metrics(metrics(complete=False)) is view
    assert cell.show_cell_candidates(candidates())._payload['network']['metrics'][0]['metric'] == 0.0


def test_geometry_or_placements_changes_clear_previously_displayed_costs():
    cell.show_cell_candidates(candidates())
    cell.show_cell_metrics(metrics())
    changed = candidates()
    changed['antenna_placements'] = {'placements': {'sector': {'azimuth_deg': 80}}}
    assert cell.show_cell_candidates(changed)._payload['network']['metrics'] == []


def test_unrelated_project_or_stale_inputs_do_not_update_view(capsys):
    view = cell.show_cell_candidates(candidates())
    cell.show_cell_metrics(metrics(project='other'))
    stale = metrics(); stale['input_hash'] = 'old'
    cell.show_cell_metrics(stale)
    assert view._payload['network']['metrics'] == []
    assert 'different project inputs' in capsys.readouterr().out


def test_failed_report_does_not_publish_new_costs(capsys):
    view = cell.show_cell_candidates(candidates())
    cell.show_cell_metrics(dict(valid=False, issues=[dict(message='Feature extraction failed')]))
    assert view._payload['network']['metrics'] == []
    assert 'Feature extraction failed' in capsys.readouterr().out


def test_candidate_display_uses_raw_mime_and_preserves_iframe_sandbox(monkeypatch):
    calls = []
    monkeypatch.setattr(cell, 'display', lambda content, **kw: calls.append((content, kw)))
    view = cell.show_cell_candidates(candidates())
    view._ipython_display_()
    payload, options = calls[0]
    assert options == dict(raw=True, display_id=view._display_id)
    assert 'sandbox="allow-scripts"' in payload['text/html']
    assert view._displayed
