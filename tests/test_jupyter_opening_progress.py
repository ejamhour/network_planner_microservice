"""Opening feedback times the stages users actually wait for."""
from types import SimpleNamespace
from threading import Event
import pytest


def test_stage_elapsed_and_total_are_recorded(capsys, monkeypatch):
    from cisei_planning_sdk_v2.jupyter import opening
    clock = iter([10.0, 12.0, 15.0, 16.0])
    monkeypatch.setattr(opening, 'monotonic', lambda: next(clock))
    progress = opening.OpeningProgress(debug=True)
    with progress.stage('Validate inputs'):
        pass
    project = SimpleNamespace()
    progress.finish(project)
    assert project.opening_timings == [{'stage':'Validate inputs','state':'completed','elapsed_seconds':3.0}]
    assert project.opening_elapsed_seconds == 6.0
    output = capsys.readouterr().out
    assert 'Opening: Validate inputs' in output
    assert 'Finished: Validate inputs — 3.0s (total 5.0s)' in output


def test_slow_stage_reports_heartbeat_and_failure(capsys):
    from cisei_planning_sdk_v2.jupyter.opening import OpeningProgress
    progress = OpeningProgress(heartbeat_seconds=.01, debug=True)
    with pytest.raises(ValueError, match='test failure'):
        with progress.stage('Restore saved outputs'):
            Event().wait(.04)
            raise ValueError('test failure')
    output = capsys.readouterr().out
    assert 'Still restore saved outputs' in output and 'Failed: Restore saved outputs' in output
    assert progress.timings[-1]['state'] == 'failed'


def test_worker_start_is_separate_from_activation(capsys):
    from cisei_planning_sdk_v2.jupyter.opening import OpeningProgress, prepare_worker
    calls = []
    project = SimpleNamespace(_client=SimpleNamespace(connect=lambda: calls.append('connect'),
        _worker_request=lambda *a: calls.append(a)))
    progress = OpeningProgress()
    prepare_worker(project, progress)
    assert calls == ['connect', ('get','/projects/active')]
    assert [item['stage'] for item in progress.timings] == ['Connect to the Networking session', 'Start or check the Networking worker']


def test_context_debug_defaults_to_quiet_but_records_timings(capsys, monkeypatch):
    from cisei_planning_sdk_v2 import SDKContext, context
    from cisei_planning_sdk_v2.jupyter.opening import OpeningProgress
    monkeypatch.setattr(context, '_context', SDKContext(debug=False))
    progress = OpeningProgress()
    with progress.stage('Validate inputs'):
        pass
    project = SimpleNamespace()
    progress.finish(project)
    output = capsys.readouterr().out
    assert output == 'Ready. The project is open.\n'
    assert project.opening_timings[0]['stage'] == 'Validate inputs'
    monkeypatch.setattr(context, '_context', SDKContext(debug=True))
    assert OpeningProgress().debug is True


def test_failures_remain_visible_without_debug(capsys):
    from cisei_planning_sdk_v2.jupyter.opening import OpeningProgress
    with pytest.raises(ValueError):
        with OpeningProgress(debug=False).stage('Activate project'):
            raise ValueError('failed')
    assert 'Failed: Activate project' in capsys.readouterr().out
