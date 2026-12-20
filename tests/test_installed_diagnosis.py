import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.calibration.api import Request, calibrate
from app.calibration.installed import installed_paths


def test_installed_paths_reject_changed_parents():
    result = dict(planned_nodes=[dict(node_id="pop", connected=True, parent=None),
                                 dict(node_id="relay", connected=False, parent="pop"),
                                 dict(node_id="leaf", connected=False, parent="relay")],
                  candidate_edges=[dict(link_id="a", kind="rf", src="pop", dst="relay"),
                                   dict(link_id="b", kind="internal", src="relay", dst="leaf")])
    assert installed_paths(result)[1]["leaf"] == ["b", "a"]
    result["planned_nodes"][2]["parent"] = "pop"
    with pytest.raises(ValueError, match="installed parent"):
        installed_paths(result)


def test_e09_full_diagnosis():
    project = Path(__file__).resolve().parents[1] / "examples_v2/projects/v2_e09_diagnostico_bro"
    files = {name: (project / name).read_text(encoding="utf8")
             for name in ("measurements.json", "result.json", "compiled_scenario.json")}
    files["model.json"] = (project / "metrics/e08_copel_rssi.json").read_text(encoding="utf8")
    index = json.loads((project / "outputs/features/index.json").read_bytes())
    entries = [e for chunk in index["chunks"] for e in json.loads((project / chunk["path"]).read_bytes())["entries"]]
    files["features.json"] = json.dumps(dict(format="cisei-feature-cache", version=1, entries=entries))
    body = Request(recipe={"version": 1}, files=files, threshold=-80.0)
    report = calibrate("diagnose", body)["report"]
    assert len(report["links"]) == 22
    assert report["installed"]["skipped_internal_records"] == 2
    assert len(report["installed"]["paths"]) == 25
    costs = {e["link_id"]: e["metric"] for e in json.loads(files["result.json"])["metric_edges"]}
    for row in report["links"]:
        assert costs[row["link_id"]] == pytest.approx(max(1, 2-(row["predicted"]+80)/10))
    measurements = json.loads(files["measurements.json"])
    row = measurements["records"][0]
    row["tx"], row["rx"] = row["rx"], row["tx"]
    body.files["measurements.json"] = json.dumps(measurements)
    with pytest.raises(HTTPException) as exc:
        calibrate("diagnose", body)
    assert exc.value.status_code == 422 and "inconsistent tx" in exc.value.detail

    body.files["measurements.json"] = json.dumps(dict(measurements, records=[]))
    missing = calibrate("diagnose", body)["report"]["installed"]["links"]
    assert missing[row["link_id"]]["prediction_only"] == pytest.approx(report["links"][0]["predicted"])
    assert all(link["category"] != "investigate" for link in missing.values())
