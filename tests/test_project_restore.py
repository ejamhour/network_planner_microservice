"""Restore a project into a different server identity without recomputing it."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from cisei_lib.project_io import project_operations
from cisei_lib.planners import GraphPlanner
from cisei_lib.planners import CellPlanner
from cisei_lib.planners.mesh.mesh_planner import MeshPlanner
from cisei_planning_sdk_v2 import OutputDeliveryError
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session, graph_project
from test_project_graph import costs
from test_feature_artifacts import featured_project
from test_placement_output import make_project


@pytest.fixture(scope='module')
def hybrid_snapshot(tmp_path_factory):
    """Use the Git index snapshot, independent of live notebook output writes."""
    root = Path(__file__).resolve().parents[1]
    relative = 'examples_v2/projects/LTE_hybrid_phase1'
    destination = tmp_path_factory.mktemp('hybrid-git-snapshot')
    command = ['git', '-c', f'safe.directory={root}']
    names = subprocess.check_output(command + ['ls-files', '-z', '--', relative], cwd=root).decode().split('\0')
    for name in filter(None, names):
        target = destination / Path(name).relative_to(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(subprocess.check_output(command + ['show', ':' + name], cwd=root))
    return destination


def remove_server_copy(store, project):
    target = store.root / project.project_id
    assert target.resolve().parent == store.root.resolve()
    if target.exists():
        shutil.rmtree(target)


def new_remote(api, previous):
    client = sdk_for(previous._client.workspace, api)
    project = client.open_project(previous.path, mode="new")
    project.sync()
    return project


def test_git_hybrid_snapshot_restores_without_private_delivery_database(runtime_session, tmp_path, monkeypatch, hybrid_snapshot):
    _, api, _ = runtime_session
    source = hybrid_snapshot
    sdk = sdk_for(tmp_path / 'client', api)
    folder = sdk.workspace / 'projects/LTE_hybrid_phase1'
    shutil.copytree(source, folder, ignore=shutil.ignore_patterns('.outputs', '.session.json'))
    assert not (folder / '.outputs').exists()
    project = sdk.open_project(folder)
    project.sync()
    assert project.validate()['valid']
    def forbidden(*args, **kwargs):
        pytest.fail('Restoring the distributed LTE snapshot must not compile or solve')
    monkeypatch.setattr(project_operations, 'build_scenario', forbidden)
    monkeypatch.setattr(CellPlanner, 'run_rpl', forbidden)
    report = project.restore()
    assert report['valid'], report
    assert all(report['restored'][key] for key in ('compiled', 'features', 'planning')), report
    assert project.activate()['valid']
    assert project.cell.get_solution()['valid']
    assert project.cell.get_metrics()['complete']
    project.close()


def test_portable_snapshot_rejects_edited_artifacts_before_restore(runtime_session, tmp_path, hybrid_snapshot):
    _, api, _ = runtime_session
    source = hybrid_snapshot
    sdk = sdk_for(tmp_path / 'client', api)
    folder = sdk.workspace / 'projects/LTE_hybrid_phase1'
    shutil.copytree(source, folder, ignore=shutil.ignore_patterns('.outputs', '.session.json'))
    project = sdk.open_project(folder)
    project.sync()
    (folder / 'result.json').write_text('{}')
    with pytest.raises(ValueError, match='missing or changed: result.json'):
        project.restore()


@pytest.mark.parametrize('missing', ['feature_chunk', 'checkpoint', 'outputs', 'delivery_records'])
def test_open_source_example_rebuilds_incomplete_outputs(runtime_session, tmp_path, monkeypatch, missing, hybrid_snapshot):
    from cisei_planning_sdk_v2.jupyter import replanning
    _, api, _ = runtime_session
    source = hybrid_snapshot
    sdk = sdk_for(tmp_path / 'client', api)
    folder = sdk.workspace / 'projects/LTE_hybrid_phase1'
    shutil.copytree(source, folder, ignore=shutil.ignore_patterns('.outputs', '.session.json'))
    old_result = (folder / 'result.json').read_bytes()
    if missing == 'feature_chunk':
        next((folder / 'outputs/features').glob('*/*.json')).unlink()
    elif missing == 'checkpoint':
        (folder / 'outputs/planning/checkpoint.json').unlink()
    elif missing == 'outputs':
        shutil.rmtree(folder / 'outputs')
    else:
        (folder / 'restore-inventory.json').unlink()
    monkeypatch.setattr(replanning, '_example_client', lambda *a, **kw: (sdk, folder))
    project = replanning.open_source_example('LTE_hybrid_phase1')
    assert project.status()['operations']['activate']['ready']
    assert (folder / 'compiled_scenario.json').is_file()
    assert not (folder / 'result.json').exists()  # No stale solution after rebuilding.
    assert not (folder / 'outputs/planning/checkpoint.json').exists()
    assert list((folder / '.outputs/rebuild-backups').glob('*/result.json'))[0].read_bytes() == old_result
    assert project.cell.build_candidate_edges(degree=3)['valid']
    project.close()


def test_restore_solved_graph_after_server_deletion(runtime_session, tmp_path, monkeypatch):
    store, api, _ = runtime_session
    old = graph_project(sdk_for(tmp_path / "client", api), "graph")
    old.activate()
    candidates = old.graph.build_candidate_edges()
    old.graph.compute_metrics(edge_metrics=costs(candidates))
    solved = old.graph.solve()
    old_id = old.project_id
    old.close()
    remove_server_copy(store, old)
    restored = new_remote(api, old)
    def forbidden(*args, **kwargs):
        pytest.fail("Restoration must not compile or solve")
    monkeypatch.setattr(project_operations, "build_scenario", forbidden)
    monkeypatch.setattr(GraphPlanner, "run_rpl", forbidden)
    report = restored.restore()
    assert report["valid"], report
    assert all(report["restored"][key] for key in ("compiled", "features", "planning", "result"))
    assert restored.project_id != old_id
    status = restored.status()
    assert status["scope"] == "storage" and restored._client.user_id is None
    assert status["saved_boundary"] == "solution"
    assert status["operations"]["activate"]["ready"]
    assert not status["operations"]["graph.solve"]["ready"]
    assert restored.activate()["checkpoint_restored"]
    status = restored.status()
    assert status["scope"] == "worker" and status["active"]
    assert restored.status(include_runtime=False)["scope"] == "storage"
    assert status["operations"]["graph.solve"]["ready"]
    assert status["operations"]["cell.solve"]["requires"][0]["code"] == "candidate_planner_mismatch"
    solution = restored.graph.get_solution()
    assert solution["planned_nodes"] == solved["planned_nodes"]
    assert solution["parameter_hash"] != solved["parameter_hash"]
    assert restored.graph.solve()["reused"]
    compiled = json.loads((restored.path / "compiled_scenario.json").read_bytes())
    assert compiled["build_report"]["inputs"]["project_id"] == restored.project_id
    checkpoint = json.loads((restored.path / "outputs/planning/checkpoint.json").read_bytes())
    assert checkpoint["inputs"]["project_id"] == restored.project_id


def test_changed_inputs_keep_features_and_report_rebuild(runtime_session, tmp_path):
    store, api, _ = runtime_session
    old = graph_project(sdk_for(tmp_path / "client", api), "graph")
    old.activate()
    candidates = old.graph.build_candidate_edges()
    old.graph.compute_metrics(edge_metrics=costs(candidates))
    old.close()
    remove_server_copy(store, old)
    old.scenario_path.write_text(old.scenario_path.read_text() + "\n# new input revision\n")
    restored = new_remote(api, old)
    report = restored.restore()
    assert report["valid"] and report["restored"]["features"]
    assert not report["restored"]["compiled"] and not report["restored"]["planning"]
    assert any(issue["code"] == "saved_inputs_changed" for issue in report["issues"])
    assert not restored.activate()["valid"]
    assert restored.status()["operations"]["build"]["ready"]
    assert not restored.status()["operations"]["activate"]["ready"]


def test_missing_current_artifact_blocks_restoration_without_partial_install(runtime_session, tmp_path):
    store, api, _ = runtime_session
    old = graph_project(sdk_for(tmp_path / "client", api), "graph")
    old.activate()
    old.graph.build_candidate_edges()
    old.close()
    remove_server_copy(store, old)
    (old.path / "outputs/planning/checkpoint.json").unlink()
    restored = new_remote(api, old)
    report = restored.restore()
    assert not report["valid"] and report["issues"][0]["code"] == "saved_artifact_missing"
    folder = store.root / restored.project_id / "workspace" / restored.project_path
    assert not (folder / "compiled_scenario.json").exists()


def test_restore_partial_features_and_continue_without_external_service(featured_project, monkeypatch):
    store, api, runtime, old = featured_project
    class Geo:
        async def get_features(self, *args, **kwargs):
            return {"dist_m": 1.0}
    async def pool(**kwargs):
        return Geo()
    runtime.get_geo_pool = pool
    first = old.graph.compute_metrics(geo_base_url="http://features.test", batch_size=2)
    assert not first["complete"]
    cursor = runtime.feature_caches[old.project_id].revision
    old.close()
    remove_server_copy(store, old)
    restored = new_remote(api, old)
    def forbidden(*args, **kwargs):
        pytest.fail("Restoration must not rebuild the candidate graph or compile")
    monkeypatch.setattr(project_operations, "build_scenario", forbidden)
    monkeypatch.setattr(GraphPlanner, "build_candidate_edges_from_rules", forbidden)
    assert restored.restore()["valid"]
    assert restored.activate()["checkpoint_restored"]
    assert runtime.feature_caches[restored.project_id].revision == cursor
    status = restored.status()
    assert status["current"]["boundary"] == "metrics_partial"
    assert status["operations"]["graph.compute_metrics"]["ready"]
    assert status["operations"]["graph.solve"]["requires"][0]["code"] == "metrics_incomplete"
    assert restored.graph.get_metrics()["batch"] == first["batch"]
    # Recompute the saved first batch through its restored raw records.
    async def no_features(**kwargs):
        pytest.fail("Restored raw records must avoid another features request")
    runtime.get_geo_pool = no_features
    assert restored.graph.compute_metrics(geo_base_url="http://features.test", batch_size=2)["valid"]


def test_restore_tuned_pruned_cell_and_its_saved_solution(runtime_session, tmp_path, monkeypatch):
    store, api, runtime = runtime_session
    old, _ = make_project(sdk_for(tmp_path / "client", api))
    old.cell.tune_sectors(prune_empty=True)
    candidates = old.cell.get_candidate_edges()
    old.cell.compute_metrics(edge_metrics=costs(candidates))
    solved = old.cell.solve()
    retained = {node.node_id for node in runtime.planning_planners[old.project_id].rpl_nodes}
    old.close()
    remove_server_copy(store, old)
    restored = new_remote(api, old)
    def forbidden(*args, **kwargs):
        pytest.fail("Restore must not tune, build candidates or solve")
    monkeypatch.setattr(CellPlanner, "tune_sectors", forbidden)
    monkeypatch.setattr(CellPlanner, "build_primary_candidates", forbidden)
    monkeypatch.setattr(GraphPlanner, "run_rpl", forbidden)
    report = restored.restore()
    assert report["valid"], report
    assert restored.activate()["checkpoint_restored"]
    assert {node.node_id for node in runtime.planning_planners[restored.project_id].rpl_nodes} == retained
    assert restored.cell.get_solution()["cell"] == solved["cell"]
    assert restored.cell.solve()["reused"]


def test_restore_mesh_preparation_without_rf_search(runtime_session, tmp_path, monkeypatch):
    import tomlkit
    from test_mesh_network_planner import inputs, Geo
    store, api, runtime = runtime_session
    client = sdk_for(tmp_path / "client", api)
    old = client.open_project(client.workspace / "projects/mesh")
    scenario, poles = inputs()
    document = tomlkit.parse(scenario.to_toml())
    document["files"] = {"poles": "poles.csv"}
    document["mesh"] = {"max_repeaters": 2, "parent_candidates": 1, "corridor_m": 10,
        "poles": {"profile_column": "device_profile", "format": "csv"}}
    old.scenario_path.write_text(tomlkit.dumps(document))
    (old.path / "poles.csv").write_text("pole_id,device_profile,x,y,mount_height_m\np,relay,500100,7200000,7\nfar,relay,503000,7200000,7\n")
    old.sync()
    old.build()
    old.activate()
    geo = Geo(scenario, poles, [(('root', 'p'), 1), (('p', 'a'), 1), (('p', 'b'), 1)])
    async def pool(**kwargs):
        return geo
    runtime.get_geo_pool = pool
    old.mesh.add_repeaters(geo_base_url="http://features.test")
    candidates = old.mesh.build_candidate_edges()
    old.close()
    remove_server_copy(store, old)
    restored = new_remote(api, old)
    async def forbidden(*args, **kwargs):
        pytest.fail("Restoration must not repeat repeater search")
    monkeypatch.setattr(MeshPlanner, "add_repeaters", forbidden)
    runtime.get_geo_pool = forbidden
    report = restored.restore()
    assert report["valid"], report
    assert restored.activate()["checkpoint_restored"]
    assert restored.mesh.get_candidate_edges()["candidate_edges"] == candidates["candidate_edges"]
    assert runtime.mesh_planners[restored.project_id].selected_poles == {"p"}


def test_restore_download_failure_recovers_without_reimporting(runtime_session, tmp_path, monkeypatch):
    store, api, _ = runtime_session
    old = graph_project(sdk_for(tmp_path / "client", api), "graph")
    old.activate()
    old.graph.build_candidate_edges()
    old.close()
    remove_server_copy(store, old)
    restored = new_remote(api, old)
    original = restored._outputs._download
    def fail(item, target):
        if item["role"] == "compiled_scenario":
            raise OSError("local disk full")
        return original(item, target)
    with monkeypatch.context() as patch:
        patch.setattr(restored._outputs, "_download", fail)
        with pytest.raises(OutputDeliveryError) as caught:
            restored.restore()
    from app.project_runtime import project_restore
    def forbidden(*args, **kwargs):
        pytest.fail("Delivery recovery must not import the project again")
    monkeypatch.setattr(project_restore, "_prepare_restore", forbidden)
    assert restored.recover_operation(caught.value.operation_id)["valid"]
    assert restored.activate()["checkpoint_restored"]


def test_saved_result_remains_retrievable_when_current_checkpoint_is_partial(runtime_session, tmp_path):
    store, api, _ = runtime_session
    old = graph_project(sdk_for(tmp_path / "client", api), "graph")
    old.activate()
    candidates = old.graph.build_candidate_edges()
    old.graph.compute_metrics(edge_metrics=costs(candidates))
    old.graph.solve()
    old.graph.compute_metrics(edge_metrics=costs(candidates)[:1])
    old.close()
    remove_server_copy(store, old)
    restored = new_remote(api, old)
    assert restored.restore()["valid"]
    assert restored.graph.get_result()["valid"]
    assert restored.activate()["checkpoint_restored"]
    assert restored.graph.get_solution()["issues"][0]["code"] == "solution_missing"


def test_legacy_example_one_restores_after_migration(runtime_session, tmp_path):
    _, api, _ = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    name = "v2_example_1_lte_planning"
    folder = sdk.workspace / "projects" / name
    root = Path(__file__).resolve().parents[1]
    relative = "examples_v2/projects/" + name
    git = ["git", "-c", f"safe.directory={root}"]
    paths = subprocess.check_output(git + ["ls-files", "-z", "--", relative], cwd=root)
    for path in filter(None, paths.decode().split("\0")):
        dest = folder / Path(path).relative_to(relative)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(subprocess.check_output(git + ["show", ":" + path], cwd=root))
    legacy = folder / "outputs/applied_antenna_placements.toml"
    original = legacy.read_bytes()
    project = sdk.open_project(folder)
    with pytest.warns(UserWarning, match="Migrated legacy"):
        project.sync()
    assert not legacy.exists()
    assert (folder / "outputs/antenna_placements_001.toml").read_bytes() == original
    assert next(folder.glob("backups/*/outputs/applied_antenna_placements.toml")).read_bytes() == original
    project.sync()
    restored = project.restore(if_available=True)["restored"]
    assert all(restored[k] for k in ("features", "compiled", "planning", "result"))
    assert project.build(if_needed=True)["skipped"]
    assert project.activate()["valid"]
    assert project.cell.get_solution()["valid"]
    reset = project.cell.remove_sector_orientations()
    assert reset["valid"] and reset["removed"]
    assert (Path(reset["backup"]) / "outputs/antenna_placements_001.toml").read_bytes() == original
    assert not project.preview_placements()["placement_layers"]
