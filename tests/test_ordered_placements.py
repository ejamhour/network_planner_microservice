"""Server contracts for ordered, independently editable working placements."""
from pathlib import Path
import shutil

import pytest
import tomlkit

from cisei_lib.project_io.compiled_scenario import build_scenario, load_compiled_scenario
from cisei_lib.project_io.diagnostics import ProjectValidationError
from cisei_lib.project_io.placements import effective_placements
from placement_protocol import sync_layers
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session
from test_placement_output import make_project


def test_cell_layers(runtime_session, tmp_path):
    store, api, runtime = runtime_session
    project, source = make_project(sdk_for(tmp_path / "client", api))
    original = source.read_bytes()
    folder = store.root / project.project_id / "workspace" / project.project_path
    name = "outputs/antenna_placements_001.toml"
    other = "outputs/antenna_placements_003.toml"
    result = project.cell.tune_sectors()
    assert result["valid"], result
    assert result["placement_layer"] == name
    layer = (folder / name).read_bytes()
    assert not (folder / "outputs/antenna_placements.toml").exists()
    assert project.sync()["inputs_changed"] is False
    assert (folder / name).read_bytes() == layer
    delta = b'[placements."tower:d0:i0"]\nazimuth_deg=0\ndowntilt_deg=5\n'
    sync_layers(store, project, tmp_path, {other: delta, name: layer})
    report = project.build()
    assert [row["level"] for row in report["placement_layers"]] == [1, 3]
    def fields(path):
        return effective_placements(load_compiled_scenario(path))["placements"]["tower:d0:i0"]
    assert fields(folder / "compiled_scenario.json")["azimuth_deg"] == 0
    assert fields(build_scenario(folder, placement_level=2, destination=tmp_path / "cut.json"))["azimuth_deg"] != 0
    assert fields(build_scenario(folder, placement_level=0, destination=tmp_path / "base.json"))["azimuth_deg"] == 0
    sync_layers(store, project, tmp_path, {})
    assert not (folder / name).exists() and not (folder / other).exists()
    assert project.build()["placement_layers"] == []
    assert source.read_bytes() == (folder / source.name).read_bytes() == original
    (folder / "outputs/antenna_placements_000.toml").write_bytes(delta)
    with pytest.raises(ProjectValidationError):
        build_scenario(folder)


def test_graph_layers(runtime_session, tmp_path):
    store, api, runtime = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    project = sdk.open_project(sdk.workspace / "projects/agu")
    root = Path(__file__).resolve().parents[1] / "examples_v2/projects/v2_example_5_1_agu_orientacao"
    for name in ("scenario.toml", "nodes.csv", "attached_equipment.csv", "antenna_library.yaml", "antenna_placements.toml"):
        shutil.copyfile(root / name, project.path / name)
    project.sync()
    assert project.build()["valid"]
    assert project.activate()["valid"]
    graph = project.graph
    assert graph.build_candidate_edges()["valid"]
    class Terrain:
        async def get_features(self, *args, **kwargs):
            return {"tx_rx_elevation_angle_rad": 0.05}
        async def point_samples(self, points, **kwargs):
            return [800 + i for i in range(len(points))]
    async def pool(**kwargs):
        return Terrain()
    runtime.get_geo_pool = pool
    def gains(level):
        report = graph.prepare_metric_inputs(placement_level=level, geo_base_url="http://features.test")
        assert report["valid"], report
        return report["records"]
    initial = gains(0)
    y = graph.tune_directional_antennas()
    first = graph.apply_directional_antennas(y["proposal_id"])
    assert first["valid"], first
    middle = gains(1)
    o = graph.tune_omni_antennas()
    second = graph.apply_omni_antennas(o["proposal_id"])
    assert second["valid"], second
    assert len(second["placement_layers"]) == 2
    assert tomlkit.parse((project.path / second["placement_layer"]).read_text()).unwrap()["placements"] == o["changes"]
    current = runtime.active_compiled_hash
    assert gains(0) == initial
    assert gains(1) == middle
    assert gains(2) == gains(None)
    assert runtime.active_compiled_hash == current
    merged = project.preview_placements()
    assert merged["valid"] and len(tomlkit.parse(merged["content"])["placements"]) == 66

    project.close()
    project = sdk.open_project(project.path)
    project.sync()
    assert project.restore(if_available=True)["restored"]["planning"]
    assert project.build(if_needed=True)["skipped"]
    assert project.activate()["checkpoint_restored"]
    graph = project.graph
    again = graph.tune_directional_antennas()
    assert again["valid"] and again["targets"] == y["targets"]
    shadows = graph.tune_omni_antennas()
    assert shadows["valid"] and shadows["changes"] == o["changes"]
    project.close()
    (project.path / second["placement_layer"]).unlink()
    project = sdk.open_project(project.path)
    project.sync()
    project.validate(raise_on_error=True)
    restored = project.restore(if_available=True)["restored"]
    assert restored["features"] and not restored["planning"] and not restored["compiled"]
    project.build(if_needed=True, raise_on_error=True)
    project.activate(raise_on_error=True)
    graph = project.graph
    assert graph.build_candidate_edges()["valid"]

    async def forbidden(**kwargs):
        pytest.fail("Changing a shadow layer must reuse the saved feature cache")
    runtime.get_geo_pool = forbidden
    assert gains(0) == initial
    assert gains(None) == middle

def test_sdk_consolidate(runtime_session, tmp_path):
    store, api, runtime = runtime_session
    project, source = make_project(sdk_for(tmp_path / "client", api))
    before = source.read_bytes()
    layer = project.path / project.cell.tune_sectors()["placement_layer"]
    data = layer.read_bytes()
    layer.write_bytes(data + b"# review")
    with pytest.raises(ValueError, match="Local project"):
        project.consolidate_placements()
    layer.write_bytes(data)
    result = project.consolidate_placements()
    backup = Path(result["backup"])
    assert (backup / source.name).read_bytes() == before
    assert (backup / "outputs" / layer.name).read_bytes() == data
    assert not layer.exists()
    assert project.consolidate_placements()["skipped"]
    layer.write_bytes(b'[placements."tower:d0:i0"]\nazimuth_deg=45\n')
    assert project.sync()["inputs_changed"]
    assert project.build()["valid"]
    assert project.activate()["valid"]
    second = project.consolidate_placements()
    assert second["backup"] != result["backup"]
    assert (backup / source.name).read_bytes() == before


def test_sdk_missing_baseline_and_rollback(runtime_session, tmp_path, monkeypatch):
    from test_placement_output import source_scenario, input_document
    store, api, runtime = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    project = sdk.open_project(sdk.workspace / "projects/absent")
    project.scenario_path.write_text(source_scenario().to_toml(), encoding="utf8")
    original = project.scenario_path.read_bytes()
    layer = project.path / "outputs/antenna_placements_003.toml"
    layer.parent.mkdir(exist_ok=True)
    data = tomlkit.dumps(input_document()).encode()
    layer.write_bytes(data)
    project.sync()
    assert project.build()["valid"]
    assert project.activate()["valid"]
    build = project.build
    def fail_once(**kwargs):
        monkeypatch.setattr(project, "build", build)
        raise ValueError("failed test build")
    monkeypatch.setattr(project, "build", fail_once)
    with pytest.raises(ValueError, match="failed test build"):
        project.consolidate_placements()
    assert project.scenario_path.read_bytes() == original
    assert not (project.path / "antenna_placements.toml").exists()
    assert layer.read_bytes() == data
    result = project.consolidate_placements()
    assert (Path(result["backup"]) / "baseline-absent").exists()
    assert Path(result["local_path"]).is_file()
    assert not layer.exists()


@pytest.mark.parametrize("change", ["add", "edit", "delete"])
def test_reopen_after_layer_change(runtime_session, tmp_path, change):
    _, api, runtime = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    project, _ = make_project(sdk)
    layer = project.path / project.cell.tune_sectors()["placement_layer"]
    project.close()
    if change == "delete":
        layer.unlink()
    else:
        if change == "add":
            layer = layer.with_name("antenna_placements_003.toml")
        layer.write_text('[placements."tower:d0:i0"]\nazimuth_deg=45\n')
    project = sdk.open_project(project.path)
    project.sync()
    report = project.restore(if_available=True)
    assert report["valid"] and not report["restored"]["compiled"]
    assert not report["restored"]["planning"]
    assert any(i["code"] == "placement_layers_changed" for i in report["issues"])
    assert project.build(if_needed=True, raise_on_error=True)["valid"]
    assert project.activate()["valid"]
    placements = tomlkit.parse(project.preview_placements()["content"])["placements"]
    assert placements["tower:d0:i0"]["azimuth_deg"] == (0 if change == "delete" else 45)
    assert layer.exists() == (change != "delete")


def test_migration_conflict_preserves_both_files(tmp_path):
    from cisei_planning_sdk_v2.placement_layers import migrate_legacy
    directory = tmp_path / "outputs"
    directory.mkdir()
    legacy = directory / "applied_antenna_placements.toml"
    layer = directory / "antenna_placements_001.toml"
    legacy.write_bytes(b"old")
    layer.write_bytes(b"new")
    with pytest.raises(ValueError, match="conflict"):
        migrate_legacy(tmp_path)
    assert legacy.read_bytes() == b"old" and layer.read_bytes() == b"new"
