"""E08 numerical compatibility between Network and the standalone SDK 1.x."""
from pathlib import Path
import shutil
import sys

import numpy as np
import pytest

from cisei_lib.legacy.core.rf import rssi_core
from cisei_lib.rf import rssi_model
from cisei_planning_sdk import BaselineProject


def test_legacy_imports_and_input_validation():
    assert rssi_core.ExpressionModel is rssi_model.ExpressionModel
    assert rssi_core.fit_expression_model is rssi_model.fit_expression_model
    for value in (True, np.bool_(True), np.inf, -np.inf, np.nan):
        assert not rssi_model.is_number(value)
    assert rssi_model.is_number(np.float64(-80))
    assert rssi_model.classify_rssi(-80, -81, -80) == "investigate"
    assert rssi_model.classify_rssi(None, -80, -80) == "unassessed"


def test_copel_fitting_parity(tmp_path, monkeypatch):
    # Use the same recipe runner for both engines to isolate model differences.
    examples = Path(__file__).resolve().parents[1] / "examples"
    data = tmp_path / "data/e08"
    data.mkdir(parents=True)
    shutil.copy(examples / "data/e08/measurements.json", data)
    source = examples / "projects/e08_baseline_copel"
    folder = tmp_path / "projects" / source.name
    folder.mkdir(parents=True)
    for name in ("baseline.json", "features.json"):
        shutil.copy(source / name, folder)
    project = BaselineProject(folder)
    project.enrich_features()
    expected = project.train()
    model_bytes = project.model_path.read_bytes()
    baseline = project.evaluate(rssi_threshold_dbm=-80.0, save=False)
    assert len(baseline["links"]) == 1890
    assert expected["stages"][-1]["evaluation"]["mae"] == pytest.approx(8.619868509515726)

    monkeypatch.setitem(sys.modules, "cisei_planning_sdk.rssi_model", rssi_model)
    assert project.train() == expected
    assert project.model_path.read_bytes() == model_bytes
    assert project.evaluate(rssi_threshold_dbm=-80.0, save=False) == baseline
