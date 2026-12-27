from pathlib import Path
import csv
import math
import pytest
import tomlkit
import asyncio
import shutil
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session, worker_disconnect
from placement_protocol import consolidated, sync_current
from cisei_lib.planners import GraphPlanner
from cisei_lib.planners.graph.directional import directional_proposal


def test_pointing_geometry_and_neighbor_policy():
    from types import SimpleNamespace as Obj
    from cisei_lib.planners.shared.antenna_planner import AntennaPlanner
    from cisei_lib.planners.graph.directional import installed_directional_targets
    point = AntennaPlanner().suggest_directional_orientation
    assert point((0, 0), (1, 0), dst_height_m=1) == {"azimuth_deg": 90, "downtilt_deg": -45}
    assert point((0, 0), (0, 1), elevation_deg=-3)["downtilt_deg"] == 3
    with pytest.raises(ValueError):
        point((0, 0), (0, 0))
    rf = dict(kind="rf", origin="installed_network")
    edges = {("a", "b"): rf, ("b", "a"): rf, ("a", "c"): dict(rf, kind="internal"),
             ("b", "c"): dict(rf, origin="candidate")}
    graph = Obj(rpl_nodes=[Obj(node_id=i, extra={"antenna_id": "y"}) for i in "abc"],
                antenna_catalog={"y": Obj(kind="yagi")}, scenario=Obj(candidate_edge_attrs=edges))
    assert installed_directional_targets(graph) == {"a": "b", "b": "a"}
    edges["a", "c"] = rf
    assert installed_directional_targets(graph) == {"b": "a", "c": "a"}


def test_directional_sdk_preview(runtime_session, tmp_path):
    store, api, runtime = runtime_session
    client = sdk_for(tmp_path / "client", api)
    root = Path(__file__).resolve().parents[1] / "examples_v2/projects/v2_example_5_antenna_tuning"
    project = client.open_project(client.workspace / "projects/pointing")
    for name in ("scenario.toml", "nodes.csv", "attached_equipment.csv", "antenna_library.yaml", "antenna_placements.toml"):
        shutil.copyfile(root / name, project.path / name)
    project.sync()
    assert project.build()["valid"]
    assert project.activate()["valid"]
    assert project.graph.build_candidate_edges()["valid"]
    original = consolidated(project)["content"]
    report = project.graph.tune_directional_antennas(adjust_downtilt=False)
    assert report["valid"], report
    assert len(report["changes"]) == 36
    source, peer = next(iter(report["targets"].items()))
    assert set(report["changes"][source]) == {"azimuth_deg"}
    calls = []
    feature_calls = []

    class Terrain:
        async def get_features(self, *args, **kwargs):
            feature_calls.append(args)
            return {"tx_rx_elevation_angle_rad": 0.05}

        async def point_samples(self, points, **kwargs):
            calls.append(points)
            return [800 + i for i in range(len(points))]
    async def pool(**kwargs):
        return Terrain()
    runtime.get_geo_pool = pool
    full = project.graph.tune_directional_antennas(geo_base_url="http://features.test")
    assert full["valid"], full
    assert len(calls) == 1 and len(calls[0]) == len(set(calls[0]))
    assert len(full["changes"]) == 36
    assert set(full["gains"]) == set(full["changes"])
    assert any(g["delta_db"] > 0 for g in full["gains"].values())
    for iid, gain in full["gains"].items():
        peak = 10.99 if iid.startswith("AGU-S-GE-043:") else 14.0
        assert gain["after_dbi"] == pytest.approx(peak)
        assert gain["before_dbi"] == pytest.approx(gain["zero_tilt_dbi"])
        assert gain["delta_db"] == pytest.approx(peak - gain["before_dbi"])
    assert all("downtilt_deg" in row for row in full["changes"].values())
    assert tomlkit.parse(full["content"])["placements"][source]["downtilt_deg"] == full["changes"][source]["downtilt_deg"]
    assert consolidated(project)["content"] == original
    assert not project.graph.apply_directional_antennas("0" * 32)["valid"]
    def inputs():
        response = project.graph.prepare_metric_inputs(geo_base_url="http://features.test")
        assert response["valid"], response.get("issues")
        return response["records"]

    before = inputs()
    fetched = len(feature_calls)
    assert fetched
    applied = project.graph.apply_directional_antennas(full["proposal_id"])
    assert applied["valid"], applied
    assert len(calls) == 1
    assert applied["changes"] == full["changes"]
    after = inputs()
    assert len(feature_calls) == fetched
    assert any(a["rx"]["ant_gain"] != b["rx"]["ant_gain"]
               for a, b in zip(before, after) if "rx" in a)
    assert all("tx" not in r for r in after if r.get("kind") == "internal")
    assert tomlkit.parse(consolidated(project)["content"]).unwrap() == tomlkit.parse(full["content"]).unwrap()
    output = project.path / "outputs/antenna_placements_001.toml"
    assert tomlkit.parse(output.read_text()).unwrap()["placements"] == full["changes"]
    assert (project.path / "antenna_placements.toml").read_bytes() == (root / "antenna_placements.toml").read_bytes()
    stale = project.graph.apply_directional_antennas(report["proposal_id"])
    assert stale["issues"][0]["code"] == "stale_directional_proposal"
    az = project.graph.tune_directional_antennas({source: peer}, adjust_downtilt=False)
    assert project.graph.apply_directional_antennas(az["proposal_id"])["valid"]
    assert tomlkit.parse(consolidated(project)["content"]).unwrap() == tomlkit.parse(full["content"]).unwrap()
    project.close()
    project = client.open_project(project.path, mode="new")
    project.sync()
    sync_current(store, project, tmp_path)
    assert project.restore()["valid"]
    assert project.activate()["checkpoint_restored"]
    assert tomlkit.parse(consolidated(project)["content"]).unwrap() == tomlkit.parse(full["content"]).unwrap()
    for file in output.parent.glob("antenna_placements_*.toml"):
        file.unlink()
    sync_current(store, project, tmp_path)
    assert project.build()["valid"]
    worker_disconnect(runtime)
    assert project.activate()["valid"]
    assert project.graph.build_candidate_edges()["valid"]
    assert inputs() == before
    assert len(feature_calls) == fetched
    assert not output.exists()
    assert consolidated(project)["content"] == original
    assert not sync_current(store, project, tmp_path)["inputs_changed"]
    assert not project.graph.tune_directional_antennas({source: source})["valid"]
    assert not project.graph.tune_directional_antennas({source: "missing"})["valid"]
    assert not project.graph.tune_directional_antennas({})["valid"]
    assert not project.graph.tune_directional_antennas({"AGU-S-GE-001:d0:i0": peer})["valid"]


def test_example5_leaf_placements_compile(tmp_path):
    import shutil
    from cisei_lib.project_io import build_scenario, load_compiled_scenario
    root = Path(__file__).resolve().parents[1] / "examples_v2/projects/v2_example_5_antenna_tuning"
    folder = shutil.copytree(root, tmp_path / "project")
    with (folder / "nodes.csv").open(encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    parents = {r["site_id"]: r["next_hop"] for r in rows if r["next_hop"]}
    leaves = set(parents) - set(parents.values())
    profiles = {r["site_id"]: r["device_profile"] for r in rows}
    yagi = {s for s in leaves if profiles[s] == "ge_radio_2"}
    assert leaves - yagi == {f"AGU-S-GE-{n}" for n in ("001", "012", "046", "057")}
    targets = {s + ":d0:i0": parents[s] + ":d0:i0" for s in yagi}
    coords = {r["site_id"] + ":d0:i0": (float(r["x"]), float(r["y"])) for r in rows}
    saved = tomlkit.parse((folder / "antenna_placements.toml").read_text()).unwrap()

    assert len(targets) == 25
    scenario = load_compiled_scenario(build_scenario(folder))
    graph = GraphPlanner(scenario)
    def preview(explicit=None, tilt=False):
        return asyncio.run(directional_proposal(graph, targets=explicit, adjust_downtilt=tilt, geo=None))
    proposal = preview()
    assert targets.items() <= proposal["targets"].items()
    rf = [pair for pair, edge in scenario.candidate_edge_attrs.items() if edge["kind"] == "rf"]
    directional = {n.node_id for n in graph.rpl_nodes
                   if graph.antenna_catalog[n.extra["antenna_id"]].kind == "directional"}
    assert len(directional) == 36
    assert set(proposal["targets"]) == directional
    assert proposal["targets"]["AGU-S-GE-043:d0:i1"] == "AGU-S-GE-045:d0:i0"
    assert proposal["targets"]["AGU-S-GE-010:d0:i0"] == "AGU-S-GE-011:d0:i0"
    assert all(sum(i in pair for pair in rf) == 1 for i in directional)
    assert profiles["AGU-S-GE-014"] == "ge_radio_1"
    for iid, fields in proposal["changes"].items():
        assert fields["azimuth_deg"] == pytest.approx(saved["placements"][iid]["azimuth_deg"])
    source, peer = next(iter(targets.items()))
    graph.edge_features[peer, source] = {"features": {"tx_rx_elevation_angle_rad": 0.05}}
    assert preview({source: peer}, True)["changes"][source]["downtilt_deg"] == pytest.approx(math.degrees(0.05))
    graph.nodes[source.split(":")[0]].site.terrain_elevation_m = 800
    graph.nodes[peer.split(":")[0]].site.terrain_elevation_m = 810
    actual = preview({source: peer}, True)["changes"][source]
    assert actual["downtilt_deg"] == pytest.approx(-math.degrees(math.atan2(10, math.dist(coords[source], coords[peer]))))
    for site_id, site in scenario.site_nodes.items():
        ant = scenario.antenna_profiles[site.interfaces[0].antenna_id]
        if site_id == "AGU-S-GE-043":
            assert len(site.interfaces) == 2
            assert all(i.extra["feeder_loss_db"] == 3.01 for i in site.interfaces)
            pairs = {f"{site_id}:d0:i{k}": f"AGU-S-GE-04{k+4}:d0:i0" for k in range(2)}
            for iid, fields in preview(pairs)["changes"].items():
                assert fields["azimuth_deg"] == pytest.approx(saved["placements"][iid]["azimuth_deg"])
        elif site_id in yagi:
            assert ant.model_id == "demo_yagi_900"
            assert ant.azimuth_deg == saved["placements"][site_id + ":d0:i0"]["azimuth_deg"]
        else:
            assert ant.model_id == {"ge_radio_1": "demo_omni_815_900",
                                    "ge_radio_2": "demo_yagi_900",
                                    "ge_radio_3": "demo_omni_250_900"}[profiles[site_id]]


def test_stage1_rssi_matches_installed_metric_and_measurements(tmp_path):
    import json
    import shutil
    from cisei_lib.project_io import build_scenario, load_compiled_scenario
    from cisei_lib.planners import GraphPlanner
    from cisei_lib.planners.shared.metric_compiler import compile_metric_spec

    root = Path(__file__).resolve().parents[1] / "examples_v2/projects"
    original = root / "v2_e13_01_diagnostico_agu"
    example = root / "v2_example_5_antenna_tuning"
    cached = json.loads((original / "enriched_features.json").read_text(encoding="utf8"))
    data = {obs["id"]: entry for entry in cached["entries"] for obs in entry.get("observations", [])}
    with (example / "stage1_rssi.csv").open(encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len(data) == 57 and sum(int(r["pattern"]) for r in rows) == 23
    spec = tomlkit.parse((original / "scenario.toml").read_text(encoding="utf8"))["metrics"]["ge_mesh"]["spec"]
    metric = compile_metric_spec(spec)
    # Read the RSSI expression before routing cost clipping. The compiler requires nonnegative output.
    probe = tomlkit.parse(spec)
    probe["expressions"]["metric"] = "-predicted_rssi_dbm"
    magnitude = compile_metric_spec(tomlkit.dumps(probe))
    for folder, column in [(original, "before_dbm"), (example, "after_dbm")]:
        assert tomlkit.parse((folder / "scenario.toml").read_text(encoding="utf8"))["metrics"]["ge_mesh"]["spec"] == spec
        work = tmp_path / folder.name
        work.mkdir()
        for name in ("scenario.toml", "nodes.csv", "attached_equipment.csv", "antenna_library.yaml", "antenna_placements.toml"):
            if (folder / name).exists():
                shutil.copyfile(folder / name, work / name)
        graph = GraphPlanner(load_compiled_scenario(build_scenario(work)))
        nodes = {n.node_id: n for n in graph.rpl_nodes}
        for row in rows:
            entry = data[row["link_id"]]
            obs = next(o for o in entry["observations"] if o["id"] == row["link_id"])
            tx, rx = (nodes[obs[k]["interface_id"]] for k in ("tx", "rx"))
            if folder == example and row["link_id"] == "AGU-S-GE-043__AGU-S-GE-045":
                tx = nodes["AGU-S-GE-043:d0:i1"]
            inputs = graph._metric_record(tx, rx, entry["features"])
            if folder == example and row["tx"] == "AGU-S-GE-043":
                assert inputs["tx"]["ant_gain"] == pytest.approx(10.99)
            predicted = float(row[column])
            assert obs["measures"]["rssi"] == float(row["measured_dbm"])
            assert -magnitude(inputs) == pytest.approx(predicted, abs=1e-7)
            assert metric(inputs) == pytest.approx(max(1, 2 - (predicted + 80) / 10))


def test_stage1_server_report_recovers_peak_gain():
    import json
    from scripts.example5_directional_report import report, ROOT
    result = asyncio.run(report())
    saved = ROOT / "v2_example_5_antenna_tuning/stage1_report.json"
    assert result == json.loads(saved.read_text(encoding="utf8"))
    assert len(result["aligned"]) == 34 and len(result["unmeasured"]) == 2
    assert len(result["links"]) == 57
    means = result["mean_endpoint_gain_dbi"]
    assert abs(means["aligned"] - means["constant"]) < 1
    for link in result["links"]:
        if link["directional"]:
            assert link["rx_aligned_dbi"] == pytest.approx(14.0)
        assert link["aligned"] - link["constant"] == pytest.approx(sum(
            link[f"{side}_aligned_dbi"] - link[f"{side}_constant_dbi"] for side in ("tx", "rx")))


def test_feeder_loss_bidirectional(tmp_path):
    from scripts.example5_directional_report import ROOT, load_graph
    from cisei_lib.planners.shared.planner_classes import validate_feeder_loss
    for invalid in (-1, True, float("inf"), float("nan"), "3"):
        with pytest.raises(ValueError, match="feeder_loss_db"):
            validate_feeder_loss(invalid)

    def record(graph, a, b):
        nodes = {n.node_id: n for n in graph.rpl_nodes}
        return graph._metric_record(nodes[a], nodes[b], {})

    for name in ("v2_example_5_antenna_tuning", "v2_e13_01_diagnostico_agu"):
        folder = shutil.copytree(ROOT / name, tmp_path / name)
        before = load_graph(folder)
        path = folder / "scenario.toml"
        heading = "[interfaces.ge_radio_2]"
        path.write_text(path.read_text(encoding="utf8").replace(
            heading, heading + "\nfeeder_loss_db = 3.01"), encoding="utf8")
        after = load_graph(folder)
        a, b = "AGU-S-GE-007:d0:i0", "AGU-S-GE-006:d0:i0"
        for src, dst, side in [(a, b, "tx"), (b, a, "rx")]:
            original = record(before, src, dst)
            original[side]["ant_gain"] -= 3.01
            assert record(after, src, dst) == original


def test_omni_graph_workflow(runtime_session, tmp_path):
    store, api, runtime = runtime_session
    client = sdk_for(tmp_path / "client", api)
    root = Path(__file__).resolve().parents[1] / "examples_v2/projects/v2_example_5_antenna_tuning"
    project = client.open_project(client.workspace / "projects/shadow")
    for name in ("scenario.toml", "nodes.csv", "attached_equipment.csv", "antenna_library.yaml", "antenna_placements.toml"):
        shutil.copyfile(root / name, project.path / name)
    src = "AGU-S-GE-014:d0:i0"
    peers = [f"AGU-S-GE-{n}:d0:i0" for n in ("011", "015", "058")]
    with (project.path / "antenna_placements.toml").open("a") as f:
        f.write(f'\n[placements."{src}"]\nazimuth_deg = 260\nshadow_opposite = true\n')
    project.sync()
    assert project.build()["valid"]
    assert project.activate()["valid"]
    g = project.graph
    assert g.build_candidate_edges()["valid"]
    original = consolidated(project)["content"]
    auto = g.tune_omni_antennas()
    assert auto["valid"], auto.get("issues")
    assert len(auto["changes"]) == 30
    assert auto["targets"][src] == peers
    assert auto["shadows"][src]["shadowed_before"] == peers[:1]
    assert not auto["shadows"][src]["shadowed_after"]
    assert not g.apply_directional_antennas(auto["proposal_id"])["valid"]
    assert not g.tune_omni_antennas({src: []})["valid"]
    assert not g.tune_omni_antennas({src: peers}, weights={src: {peers[0]: -1}})["valid"]
    assert consolidated(project)["content"] == original
    directional = g.tune_directional_antennas(adjust_downtilt=False)
    assert g.apply_directional_antennas(directional["proposal_id"])["valid"]
    assert not g.apply_omni_antennas(auto["proposal_id"])["valid"]
    path = project.path / "outputs/antenna_placements_001.toml"
    preview = g.tune_omni_antennas({src: peers}, shadow_width_deg=200, shadow_loss_db=6,
                                  weights={src: {peers[0]: 100}})
    assert preview["valid"], preview.get("issues")
    assert peers[0] not in preview["shadows"][src]["shadowed_after"]
    applied = g.apply_omni_antennas(preview["proposal_id"])
    assert applied["valid"]
    assert tomlkit.parse(path.read_text()).unwrap()["placements"] == directional["changes"]
    second = project.path / applied["placement_layer"]
    assert tomlkit.parse(second.read_text()).unwrap()["placements"] == preview["changes"]
    assert tomlkit.parse(consolidated(project)["content"]).unwrap() == tomlkit.parse(preview["content"]).unwrap()
    for file in (path, second):
        file.unlink()
        sync_current(store, project, tmp_path)
        assert project.build()["valid"]
        worker_disconnect(runtime)
        assert project.activate()["valid"]
        if file == path:
            assert tomlkit.parse(consolidated(project)["content"])["placements"][src]["shadow_width_deg"] == 200
    assert consolidated(project)["content"] == original
    project.close()
