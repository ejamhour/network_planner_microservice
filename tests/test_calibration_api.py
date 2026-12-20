import json
from pathlib import Path
import shutil

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.calibration.api import router
from app.calibration.expressions import compile_expression
from cisei_planning_sdk import BaselineProject as Original
from cisei_planning_sdk_v2.baseline import BaselineProject
from cisei_planning_sdk_v2 import PlanningClient


@pytest.mark.parametrize("expr", ["np.load(tx.path)", "math.__dict__", "tx.pw ** 1000", "features.x[0]"])
def test_disallowed_expression(expr):
    with pytest.raises(ValueError):
        compile_expression(expr)


def test_calibration_api(tmp_path):
    root = Path(__file__).resolve().parents[1]
    source = root / "examples_v2/projects/v2_e08_baseline_copel"
    folder = tmp_path / "study"
    folder.mkdir()
    for name in ("features.json", "measurements.json", "baseline.json"):
        shutil.copy(source / name, folder)
    old = Original(folder, workspace=folder)
    old.enrich_features()
    expected = old.train()
    predictions = old.evaluate(rssi_threshold_dbm=-80)
    model = old.model_path.read_bytes()
    metric = old.export_metric(required_rssi_dbm=-80).read_bytes()
    app = FastAPI()
    app.include_router(router)
    client = PlanningClient("http://testserver", workspace=tmp_path)
    client.session = TestClient(app)
    project = BaselineProject(client, folder)
    assert project.enrich_features()["added"] == 2278
    report = project.train()
    assert report["stages"] == expected["stages"]
    saved = json.loads(old.model_path.read_bytes())
    assert saved.pop("quantity") == {"target": "measures.rssi", "unit": "dBm", "better": "higher"}
    assert saved == json.loads(model)
    predictions["model_sha256"] = report["model_sha256"]
    assert project.evaluate(rssi_threshold_dbm=-80) == predictions
    assert project.export_metric(required_rssi_dbm=-80).read_bytes() == metric
    edges = project._request("inspect", ["enriched_features.json", "model.json", "evaluation.json"],
                             min_abs_error_db=20, limit=50)
    assert len(edges) == 50
    assert abs(edges[0]["residual"]) >= abs(edges[-1]["residual"]) >= 20
    with pytest.raises(ValueError):
        project.export_metric(required_rssi_dbm=-80, db_per_cost=0)
    assert old.metric_path.read_bytes() == metric
    with pytest.raises(ValueError):
        project._request("enrich", [])

@pytest.mark.parametrize("values", [{}, {"snr": True}, {"snr": float("inf")}, {"": 1}, {"rssi": -40, "loss": None}])
def test_invalid_measures(values):
    from app.calibration.baseline_features import observation
    with pytest.raises(ValueError):
        observation(dict(id="a", tx=dict(name="A", pw=1, ant_gain=0),
                         rx=dict(name="B", ant_gain=0), measures=values),
                    dict(tx=[0, 0], rx=[0, 1], tx_ha=1, rx_ha=1))


def test_loss_only(tmp_path):
    from cisei_lib.planners.shared.metric_compiler import compile_metric_spec
    from cisei_planning_sdk_v2.ui.baseline_view import evaluation_view
    source = Path(__file__).resolve().parents[1] / "examples_v2/projects/v2_e08_baseline_copel"
    recipe = json.loads((source / "baseline.json").read_bytes())
    recipe.update(filters=[], quantity={"unit": "%", "better": "lower"},
                  stages=[{"name": "loss", "fit": {"fixed_terms": {}, "learned_terms": {"x": "features.fspl"},
                                                     "y_expr": "measures.loss_rate", "max_iter": 50}}])
    (tmp_path / "baseline.json").write_text(json.dumps(recipe))
    shutil.copy(source / "features.json", tmp_path)
    data = json.loads((source / "measurements.json").read_bytes())
    data["records"] = data["records"][:50]
    for row in data["records"]:
        row["measures"] = {"loss_rate": row["measures"]["loss_rate"]}
    (tmp_path / "measurements.json").write_text(json.dumps(data))
    app = FastAPI()
    app.include_router(router)
    client = PlanningClient("http://testserver", workspace=tmp_path)
    client.session = TestClient(app)
    project = BaselineProject(client, tmp_path)
    project.enrich_features()
    project.train()
    from cisei_lib.rf.rssi_model import ExpressionModel
    model = ExpressionModel.load(project.files["model.json"])
    assert model.quantity == {"target": "measures.loss_rate", "unit": "%", "better": "lower"}
    assert ExpressionModel.from_dict(model.to_dict()).quantity == model.quantity
    with pytest.raises(ValueError, match="quantity"):
        ExpressionModel.from_dict(dict(model.to_dict(), y_expr="measures.snr"))
    project.recipe = {"version": 1, "quantity": {"better": "higher"}}
    with pytest.raises(ValueError, match="conflicts"):
        project.evaluate(threshold=5)
    project.recipe = {"version": 1}
    report = project.evaluate(threshold=5)
    assert len(report["links"]) == 50
    assert report["quantity"]["unit"] == "%"
    for row in report["links"]:
        assert (row["category"] == "satisfactory") == (max(row["measured"], row["predicted"]) <= 5)
    assert "loss_rate previsto" in evaluation_view(report)
    metric = project.export_metric(threshold=5, units_per_cost=2).read_text()
    compile_metric_spec(metric)
    assert "2.0 +" in metric
    project.recipe = recipe
    project.recipe.pop("quantity")
    project.recipe["stages"][0]["fit"]["y_expr"] = "measures.snr"
    with pytest.raises(ValueError, match="measures.snr"):
        project.train()
