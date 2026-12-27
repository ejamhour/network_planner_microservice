"""Antenna UI state and independent workflows."""
import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

from cisei_planning_sdk_v2.jupyter import AntennaPlanningPanel


def test_independent_antenna_controls(tmp_path):
    graph = Mock()
    graph.get_candidate_edges.return_value = {"valid": True}
    graph.prepare_metric_inputs.return_value = {"complete": True, "records": []}
    graph.tune_directional_antennas.return_value = {"proposal_id": "p", "changes": {}}
    graph.tune_omni_antennas.return_value = {"proposal_id": "s", "shadows": {}}
    graph.apply_omni_antennas.return_value = {"valid": True}
    graph.reset_directional_antennas.return_value = {"removed": True}
    preview = Mock(return_value={"placement_layers": [{"level": 1}, {"level": 3}]})
    panel = AntennaPlanningPanel(SimpleNamespace(path=tmp_path, graph=graph, preview_placements=preview))
    assert not graph.mock_calls
    assert not panel.buttons["compare"].disabled

    async def exercise():
        await panel.run("reference")
        graph.reset_directional_antennas.assert_not_called()
        graph.reset_omni_antennas.assert_not_called()
        assert not panel.buttons["compare"].disabled
        await panel.run("shadow")
        await panel.run("point")
        assert not panel.buttons["apply_shadow"].disabled
        assert not panel.buttons["apply_point"].disabled
        await panel.run("apply_shadow")
        graph.apply_omni_antennas.assert_called_once_with("s")
        assert panel.buttons["apply_point"].disabled
        await panel.run("compare")
        assert "Atual (dB)" in panel.views["compare"].value
        assert "reset_point" not in panel.buttons
        previous = panel.summary.value
        graph.prepare_metric_inputs.side_effect = ValueError("failure")
        await panel.run("reference")
        assert panel.summary.value == previous
        assert not panel.progress.value
        assert "Nível 1 (dB)" in panel.views["compare"].value
        assert [c.kwargs["placement_level"] for c in graph.prepare_metric_inputs.call_args_list] == [0, 0, 1, 3, 0]

    asyncio.run(exercise())


def test_metric_progress_cleanup(monkeypatch):
    import pytest
    from cisei_planning_sdk_v2.jupyter import metric_progress as ui
    from cisei_planning_sdk_v2.planners import common

    widget = Mock()
    monkeypatch.setattr(ui, "get_ipython", lambda: SimpleNamespace(kernel=True))
    monkeypatch.setattr(ui, "HTML", lambda: widget)
    monkeypatch.setattr(ui, "display", Mock())

    def request(*args, **kwargs):
        assert "<progress" in widget.value and "nível 0" in widget.value
        raise ValueError("test failure")

    monkeypatch.setattr(common, "_preview_inputs", request)
    with pytest.raises(ValueError, match="test failure"):
        common.prepare_metric_inputs(None, placement_level=0)
    assert widget.value == ""
    widget.close.assert_called_once()
