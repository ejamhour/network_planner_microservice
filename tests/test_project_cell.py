"""Cell execution owns its stages and preserves effective tuned placements."""
import json
from pathlib import Path

import pytest
import tomlkit
from cisei_planning_sdk_v2.ui import VisNetworkView
from cisei_lib.project_io.operation_outputs import OperationOutputs

from test_project_storage import storage, sdk_for
from test_sdk_viewers import Payload
from test_project_runtime import runtime_session, worker_disconnect
from test_placement_output import make_project
from test_project_graph import costs


def test_reset_cell_orientations_after_resume_preserves_features(runtime_session, tmp_path):
    _, api, runtime = runtime_session
    project, source = make_project(sdk_for(tmp_path / "client", api))
    compiled = project.path / "compiled_scenario.json"
    inputs = (compiled.read_bytes(), source.read_bytes())
    placements = project.path / "outputs/antenna_placements.toml"
    original = tomlkit.parse(placements.read_text()).unwrap()
    applied = project.path / "outputs/applied_antenna_placements.toml"

    class Geo:
        async def get_features(self, *args, **kwargs):
            return {"dist_m": 100.0}

    async def pool(**kwargs):
        return Geo()

    runtime.get_geo_pool = pool
    assert project.cell.compute_metrics(geo_base_url="http://features.test")["complete"]
    assert project.cell.apply_sector_orientations()["valid"]
    assert applied.is_file()
    assert compiled.read_bytes() != inputs[0]
    assert tomlkit.parse(placements.read_text()).unwrap() != original
    assert project.build()["applied_placements_sha256"]
    # A new remote project must restore the generated placement as a compiler dependency.
    project.close()
    project = project._client.open_project(project.path, mode="new")
    project.sync()
    assert project.restore()["valid"]
    assert project.activate()["checkpoint_restored"]
    cache = project.path / "outputs/features/index.json"
    saved_cache = cache.read_bytes()

    async def no_features(**kwargs):
        pytest.fail("Reset and recalculation of cached links should not contact Features")

    runtime.get_geo_pool = no_features
    reset = project.cell.remove_sector_orientations()
    assert reset["valid"] and reset["reset_sites"] == ["tower"], reset
    assert tomlkit.parse(placements.read_text()).unwrap() == original
    assert cache.read_bytes() == saved_cache
    assert not applied.exists()
    assert source.read_bytes() == inputs[1]
    assert "applied_placements_sha256" not in json.loads(compiled.read_bytes())["build_report"]
    assert project.cell.solve()["issues"][0]["code"] == "metrics_incomplete"
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert project.cell.compute_metrics(geo_base_url="http://features.test")["complete"]
    solved = project.cell.solve()
    assert solved["valid"]
    assert project.cell.reset_sector_orientations()["reset_sites"] == []
    assert project.cell.get_solution()["parameter_hash"] == solved["parameter_hash"]
    project.close()
    project = project._client.open_project(project.path, mode="new")
    project.sync()
    assert project.restore()["valid"]
    assert project.activate()["checkpoint_restored"]
    assert not applied.exists()


def test_complete_cell_workflow_tuned_result_and_worker_independent_retrieval(runtime_session, tmp_path, monkeypatch):
    _, api, runtime = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    project, source = make_project(sdk)
    original = source.read_bytes()
    assert project.cell.solve()["issues"][0]["code"] == "metrics_incomplete"
    assert project.cell.tune_sectors()["valid"]
    candidates = project.cell.get_candidate_edges()
    assert candidates["candidate_edges"]
    assert project.cell.evaluate(rank_threshold=2)["issues"][0]["code"] == "solution_missing"
    assert not (project.path / "evaluation.json").exists()
    snapshot = candidates["antenna_placements"]
    assert snapshot == tomlkit.parse((project.path / "outputs/antenna_placements.toml").read_text()).unwrap()
    viewer_data = Payload(VisNetworkView.from_candidates(candidates).to_html()).value["network"]
    assert viewer_data["placements"] == snapshot
    metrics = project.cell.compute_metrics(edge_metrics=costs(candidates))
    assert metrics["complete"]
    refreshed = project.cell.get_metrics()
    assert refreshed["stage"] == "cell_metrics"
    assert refreshed["metrics"] == metrics["metrics"]
    first = project.cell.solve(parent_set_size=1)
    assert first["valid"] and first["stage"] == "cell_solve", first
    saved = json.loads((project.path / "result.json").read_bytes())
    saved_edges = {(row["src"], row["dst"]): row for row in saved["metric_edges"]}
    for row in metrics["metrics"]:
        edge = saved_edges[row["src"], row["dst"]]
        assert row["tech"] == edge["tech"] == "lte"
        assert row["distance_m"] == edge["distance_m"] > 0
    evaluation = project.cell.evaluate(rank_threshold=2)
    assert evaluation["valid"] and evaluation["file"] == "evaluation.json"
    assert evaluation["solution_hash"] == first["parameter_hash"]
    evaluation_file = project.path / evaluation["file"]
    server_file = OperationOutputs(*runtime.active_project_source).folder / evaluation["file"]
    assert evaluation_file.read_bytes() == server_file.read_bytes()
    reviewed = json.loads(evaluation_file.read_bytes())
    assert reviewed["quality_summary"] == evaluation["quality_summary"]
    assert reviewed["result_edges"]
    assert all(row["tech"] == "lte" and row["distance_m"] > 0 for row in reviewed["result_edges"])
    assert json.loads((project.path / "result.json").read_bytes()) == saved
    assert first["cell"]["client_service"][0]["served"]
    assert first["cell"]["cell_load"] and first["cell"]["sectors"]
    placements = first["antenna_placements"]["placements"]
    assert snapshot == first["antenna_placements"]
    assert placements["tower:d0:i0"]["azimuth_deg"] != 0
    assert placements["tower:d0:i1"]["azimuth_deg"] == 180
    assert project.cell.get_solution()["antenna_placements"] == first["antenna_placements"]
    engine = runtime.cell_planners[project.project_id]
    with monkeypatch.context() as patch:
        patch.setattr(engine, "run_rpl", lambda **kw: pytest.fail("Exact Cell solve should reuse saved output"))
        assert project.cell.solve()["reused"]
    # Removing applied placements requires a fresh solution on the baseline compilation.
    assert project.cell.remove_sector_orientations()["valid"]
    changed_candidates = project.cell.get_candidate_edges()
    project.cell.compute_metrics(edge_metrics=costs(changed_candidates))
    second = project.cell.solve()
    assert second["valid"] and not second["reused"]
    assert second["parameter_hash"] != first["parameter_hash"]
    assert project.graph.get_result()["issues"][0]["code"] == "result_planner_mismatch"
    assert project.cell.get_result(parameter_hash=first["parameter_hash"])["issues"][0]["code"] == "result_parameters_mismatch"
    exported = project.save_placements()
    assert tomlkit.parse(exported["content"]).unwrap() == second["antenna_placements"]
    assert source.read_bytes() == original
    worker_disconnect(runtime)
    resumed_sdk = sdk_for(sdk.workspace, api)
    resumed = resumed_sdk.open_project(project.path, mode="resume")
    saved = resumed.cell.save_result()
    assert saved["valid"] and resumed_sdk.user_id is None
    data = json.loads(Path(saved["local_path"]).read_text())
    assert data["project_run"]["planner"] == "cell"
    assert data["antenna_placements"] == second["antenna_placements"]
    assert data["cell"]["primary_tech"] == "lte"


def test_cell_feature_metrics_use_tuned_gain_and_preview_does_not_invalidate_solution(runtime_session, tmp_path):
    _, api, runtime = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    spec = 'version = 1\nresult = "metric"\n[expressions]\nmetric = "tx.ant_gain"'
    project, _ = make_project(sdk, metric_spec=spec)
    project.cell.tune_sectors()
    assert not project.cell.compute_metrics(edge_metrics=[])["complete"]
    assert project.cell.solve()["issues"][0]["code"] == "metrics_incomplete"
    class Geo:
        async def get_features(self, *args, **kw):
            return {"dist_m": 100.0}
    async def pool(**kwargs):
        return Geo()
    runtime.get_geo_pool = pool
    metric = project.cell.compute_metrics(geo_base_url="http://features.test", batch_size=1)
    assert metric["valid"] and metric["complete"], metric
    assert json.loads((project.path / "outputs/features/index.json").read_bytes())["entry_count"] > 0
    assert metric["metrics"][0]["metric"] > 5  # Tuned boresight reaches the actual RF metric.
    assert project.cell.solve()["valid"]
    checkpoint = (project.path / "outputs/planning/checkpoint.json").read_bytes()
    preview = project.cell.tune_sectors(apply_rotation=False)
    assert (project.path / "outputs/planning/checkpoint.json").read_bytes() == checkpoint
    assert preview["valid"]
    assert project.cell.get_solution()["valid"]
    assert project.cell.tune_sectors()["valid"]
    assert project.cell.get_solution()["valid"]
    assert project.cell.remove_sector_orientations()["valid"]
    assert project.cell.get_solution()["issues"][0]["code"] == "solution_missing"
    assert project.cell.solve()["issues"][0]["code"] == "metrics_incomplete"
    project.scenario_path.write_text(project.scenario_path.read_text() + '\n# changed\n', encoding="utf-8")
    project.sync()
    assert project.cell.compute_metrics(edge_metrics=[])["issues"][0]["code"] == "active_project_outdated"
    assert project.cell.get_result()["issues"][0]["code"] == "result_outdated"
    project.close()
