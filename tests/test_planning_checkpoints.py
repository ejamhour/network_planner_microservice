"""Resume current SDK v2 stages without redoing accepted planning work."""
import json
from pathlib import Path

import pytest
import tomlkit

from app.project_runtime import planning_checkpoints
from app.project_runtime.planning_checkpoints import CHECKPOINT
from cisei_lib.planners import GraphPlanner, CellPlanner
from cisei_lib.planners.mesh.mesh_planner import MeshPlanner
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_planning_sdk_v2 import OutputDeliveryError, ActiveProjectExists
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session, graph_project, worker_disconnect
from test_project_graph import costs
from test_placement_output import make_project
from test_feature_artifacts import featured_project


def test_partial_costs_and_solved_network_restore_without_algorithms(runtime_session, tmp_path, monkeypatch):
    store, api, runtime = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "graph")
    project.activate()
    candidates = project.graph.build_candidate_edges()
    partial = project.graph.compute_metrics(edge_metrics=costs(candidates)[:2])
    assert not partial["complete"]
    current_candidates = project.graph.get_candidate_edges()
    worker_disconnect(runtime)
    def forbidden(*args, **kwargs):
        pytest.fail("Restoration must not rerun a planning algorithm")
    with monkeypatch.context() as patch:
        patch.setattr(GraphPlanner, "build_candidate_edges_from_rules", forbidden)
        patch.setattr(GraphPlanner, "run_rpl", forbidden)
        assert project.activate()["checkpoint_restored"]
        assert project.graph.get_candidate_edges() == current_candidates
        assert project.graph.get_metrics() == partial
    assert project.graph.compute_metrics(edge_metrics=costs(candidates))["complete"]
    solved = project.graph.solve()
    result = project.path / "result.json"
    assert json.loads(result.read_bytes())["project_run"]["parameter_hash"] == solved["parameter_hash"]
    assert result.read_bytes() == (store.root / project.project_id / "workspace" / project.project_path / "result.json").read_bytes()
    metrics = project.graph.get_metrics()
    worker_disconnect(runtime)
    with monkeypatch.context() as patch:
        patch.setattr(GraphPlanner, "run_rpl", forbidden)
        assert project.activate()["checkpoint_restored"]
        assert project.graph.get_solution()["planned_nodes"] == solved["planned_nodes"]
        assert project.graph.get_metrics() == metrics
        assert project.graph.solve()["reused"]


def test_metric_batch_continues_from_saved_offset(featured_project):
    _, _, runtime, project = featured_project
    fetched = []
    class Geo:
        async def get_features(self, *args, **kwargs):
            fetched.append(args)
            return {"dist_m": 1.0}
    async def pool(**kwargs):
        return Geo()
    runtime.get_geo_pool = pool
    first = project.graph.compute_metrics(geo_base_url="http://features.test", batch_size=2)
    assert not first["complete"]
    count = len(fetched)
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert len(fetched) == count
    assert project.graph.get_metrics() == first
    offset = project.graph.get_metrics()["batch"]["next_offset"]
    while True:
        report = project.graph.compute_metrics(geo_base_url="http://features.test", batch_size=2, batch_offset=offset)
        assert report["valid"]
        if report["complete"]:
            break
        offset = report["batch"]["next_offset"]
    assert runtime.planning_runs[project.project_id].metrics_ready
    assert len(runtime.planning_runs[project.project_id].metric_requests) > 1


def test_cell_tuning_pruned_interfaces_and_solution_survive_restore(runtime_session, tmp_path, monkeypatch):
    _, api, runtime = runtime_session
    project, source = make_project(sdk_for(tmp_path / "client", api))
    original_source = source.read_bytes()
    original_ids = {node.node_id for node in runtime.planning_planners[project.project_id].rpl_nodes}
    assert project.cell.tune_sectors(prune_empty=True)["valid"]
    effective = project.cell.get_candidate_edges()["antenna_placements"]
    retained = {node.node_id for node in runtime.planning_planners[project.project_id].rpl_nodes}
    assert retained < original_ids
    rotations = dict(runtime.cell_planners[project.project_id].sector_rotation_by_site)
    candidates = project.cell.get_candidate_edges()
    worker_disconnect(runtime)
    def forbidden(*args, **kwargs):
        pytest.fail("Restore must not repeat tuning or generate new candidates")
    with monkeypatch.context() as patch:
        patch.setattr(CellPlanner, "tune_sectors", forbidden)
        patch.setattr(CellPlanner, "build_primary_candidates", forbidden)
        assert project.activate()["checkpoint_restored"]
        assert project.cell.get_candidate_edges() == candidates
        assert runtime.cell_planners[project.project_id].sector_rotation_by_site == rotations
        assert project.cell.get_candidate_edges()["antenna_placements"] == effective
    assert {node.node_id for node in runtime.planning_planners[project.project_id].rpl_nodes} == retained
    assert source.read_bytes() == original_source
    project.cell.compute_metrics(edge_metrics=costs(candidates))
    solved = project.cell.solve()
    assert solved["valid"] and (project.path / "result.json").is_file()
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert project.cell.get_solution()["cell"] == solved["cell"]


def test_mesh_expansion_and_candidate_boundary_restore_without_search(runtime_session, tmp_path, monkeypatch):
    from test_mesh_network_planner import inputs, Geo
    _, api, runtime = runtime_session
    project = sdk_for(tmp_path / "client", api).open_project(tmp_path / "client/projects/mesh")
    scenario, poles = inputs()
    document = tomlkit.parse(scenario.to_toml())
    document["files"] = {"poles": "poles.csv"}
    document["mesh"] = {"max_repeaters": 2, "parent_candidates": 1, "corridor_m": 10,
                        "poles": {"profile_column": "device_profile", "format": "csv"}}
    project.scenario_path.write_text(tomlkit.dumps(document))
    (project.path / "poles.csv").write_text("pole_id,device_profile,x,y,mount_height_m\np,relay,500100,7200000,7\nfar,relay,503000,7200000,7\n")
    project.sync()
    project.build()
    project.activate()
    geo = Geo(scenario, poles, [(('root', 'p'), 1), (('p', 'a'), 1), (('p', 'b'), 1)])
    async def pool(**kwargs):
        return geo
    runtime.get_geo_pool = pool
    assert project.mesh.add_repeaters(geo_base_url="http://features.test")["valid"]
    assert (project.path / "outputs/mesh_preparation.json").is_file()
    checkpoint = json.loads((project.path / CHECKPOINT).read_bytes())
    assert "poles" not in checkpoint["mesh"]["options"]
    worker_disconnect(runtime)
    async def forbidden(*args, **kwargs):
        pytest.fail("Restore must not repeat RF search")
    monkeypatch.setattr(MeshPlanner, "add_repeaters", forbidden)
    runtime.get_geo_pool = forbidden
    assert project.activate()["checkpoint_restored"]
    assert runtime.mesh_planners[project.project_id].selected_poles == {"p"}
    assert set(runtime.mesh_planners[project.project_id].poles) == {"p", "far"}
    candidates = project.mesh.build_candidate_edges()
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert project.mesh.get_candidate_edges() == candidates


def test_corrupt_checkpoint_blocks_atomic_activation_and_changed_inputs_start_fresh(runtime_session, tmp_path):
    store, api, runtime = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "graph")
    project.activate()
    project.graph.build_candidate_edges()
    outputs = OperationOutputs(store, {"project_id": project.project_id, "project_path": project.project_path})
    publication = outputs.checkpoint("planning")
    outputs.download(publication["outputs"]["operation_id"], CHECKPOINT)[0].write_bytes(b"invalid")
    worker_disconnect(runtime)
    report = project.activate()
    assert not report["valid"] and report["issues"][0]["code"] == "invalid_planning_checkpoint"
    assert runtime.active_project is None and not runtime.planning_scenarios
    project.scenario_path.write_text(project.scenario_path.read_text() + "\n# new revision\n")
    project.sync()
    project.build()
    report = project.activate()
    assert report["valid"] and not report["checkpoint_restored"]
    assert project.graph.get_candidate_edges()["issues"][0]["code"] == "candidate_graph_missing"


def test_failed_local_solve_delivery_recovers_without_resolving(runtime_session, tmp_path, monkeypatch):
    _, api, runtime = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "graph")
    project.activate()
    candidates = project.graph.build_candidate_edges()
    project.graph.compute_metrics(edge_metrics=costs(candidates))
    download = project._outputs._download
    def fail(item, target):
        if item["role"] == "result":
            raise OSError("local disk unavailable")
        return download(item, target)
    with monkeypatch.context() as patch:
        patch.setattr(project._outputs, "_download", fail)
        with pytest.raises(OutputDeliveryError) as caught:
            project.graph.solve()
    def forbidden(*args, **kwargs):
        pytest.fail("Download recovery must not solve")
    monkeypatch.setattr(GraphPlanner, "run_rpl", forbidden)
    assert project.recover_operation(caught.value.operation_id)["valid"]
    assert (project.path / "result.json").is_file()


def test_publication_failure_keeps_previous_checkpoint(runtime_session, tmp_path, monkeypatch):
    store, api, runtime = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "graph")
    project.activate()
    candidates = project.graph.build_candidate_edges()
    project.graph.compute_metrics(edge_metrics=costs(candidates))
    previous = project.graph.get_metrics()
    outputs = OperationOutputs(store, {"project_id": project.project_id, "project_path": project.project_path})
    accepted = outputs.checkpoint("planning")
    write = planning_checkpoints.write_json_output
    def fail(path, document):
        if str(path).endswith(CHECKPOINT):
            raise OSError("server checkpoint storage failure")
        return write(path, document)
    with monkeypatch.context() as patch:
        patch.setattr(planning_checkpoints, "write_json_output", fail)
        with pytest.raises(OutputDeliveryError):
            project.graph.build_candidate_edges()
    assert outputs.checkpoint("planning") == accepted
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert project.graph.get_metrics() == previous


def test_restore_repairs_a_newer_unpublished_result_from_last_checkpoint(runtime_session, tmp_path):
    store, api, runtime = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "graph")
    project.activate()
    candidates = project.graph.build_candidate_edges()
    project.graph.compute_metrics(edge_metrics=costs(candidates))
    solved = project.graph.solve()
    saved = (project.path / "result.json").read_bytes()
    server_result = store.root / project.project_id / "workspace" / project.project_path / "result.json"
    server_result.write_text('{"unpublished":true}')
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert server_result.read_bytes() == saved
    assert project.graph.get_solution()["parameter_hash"] == solved["parameter_hash"]


def test_changed_compiled_artifact_cannot_reuse_old_active_state(runtime_session, tmp_path, monkeypatch):
    from cisei_lib.project_io import project_operations
    _, api, runtime = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "graph")
    project.activate()
    candidates = project.graph.build_candidate_edges()
    project.graph.compute_metrics(edge_metrics=costs(candidates))
    original_result = project.graph.solve()
    previous = runtime.active_compiled_hash
    build = project_operations.build_scenario
    def changed(folder, **kwargs):
        report = build(folder, **kwargs)
        path = Path(folder) / "compiled_scenario.json"
        document = json.loads(path.read_bytes())
        document["build_report"]["options"]["coordinate_warning_tolerance_m"] += 1
        path.write_text(json.dumps(document))
        report["options"] = document["build_report"]["options"]
        return report
    monkeypatch.setattr(project_operations, "build_scenario", changed)
    assert project.build()["valid"]
    assert runtime.active_compiled_hash == previous
    assert project.graph.get_result()["issues"][0]["code"] == "result_compilation_outdated"
    stale = project.graph.compute_metrics(edge_metrics=[])
    assert not stale["valid"] and stale["issues"][0]["code"] == "active_compiled_outdated"
    report = project.activate()
    assert not report["reused"]
    assert project.activate()["reused"]
    assert report["valid"] and not report["checkpoint_restored"]
    assert runtime.active_compiled_hash != previous
    candidates = project.graph.build_candidate_edges()
    project.graph.compute_metrics(edge_metrics=costs(candidates))
    new_result = project.graph.solve()
    assert not new_result["reused"] and new_result["parameter_hash"] != original_result["parameter_hash"]


def test_intentionally_empty_candidates_remain_empty_after_restore(runtime_session, tmp_path, monkeypatch):
    _, api, runtime = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "empty")
    document = tomlkit.parse(project.scenario_path.read_text())
    document["net"] = {}
    project.scenario_path.write_text(tomlkit.dumps(document))
    project.sync()
    project.build()
    project.activate()
    candidates = project.graph.build_candidate_edges()
    assert candidates["valid"] and not candidates["candidate_edges"]
    assert candidates["diagnostics"]["issues"][0]["code"] == "no_candidate_links"
    worker_disconnect(runtime)
    def forbidden(*args, **kwargs):
        pytest.fail("An empty accepted candidate graph must not trigger rebuilding")
    monkeypatch.setattr(GraphPlanner, "build_candidate_edges_from_rules", forbidden)
    assert project.activate()["checkpoint_restored"]
    assert project.graph.get_candidate_edges() == candidates


def test_planner_mutation_preserves_active_project_prompt_condition(runtime_session, tmp_path):
    _, api, runtime = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    first, second = graph_project(sdk, "first"), graph_project(sdk, "second")
    first.activate()
    with pytest.raises(ActiveProjectExists) as caught:
        second.graph.build_candidate_edges()
    assert caught.value.active_project_id == first.project_id
