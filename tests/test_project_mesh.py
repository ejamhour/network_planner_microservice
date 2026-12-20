"""SDK v2 Mesh execution, pruning and durable continuation without new algorithms."""
import json

import pytest
import tomlkit

from cisei_lib.planners import GraphPlanner, MeshPlanner
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_planning_sdk_v2 import OutputDeliveryError
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session, worker_disconnect
from test_mesh_network_planner import inputs, Geo


@pytest.fixture
def mesh_project(runtime_session, tmp_path, request):
    store, api, runtime = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    project = sdk.open_project(sdk.workspace / "projects/mesh")
    scenario, poles = inputs()
    document = tomlkit.parse(scenario.to_toml())
    if getattr(request, "param", None) in ("installed", "installed_rules"):
        document["net"] = {"candidate_edges": [dict(src="root:d0:i0", dst="a:d0:i0",
                                                    kind="rf", link_id="installed")]}
        if request.param == "installed_rules":
            document["net"]["connectivity"] = [dict(kind="rf", tech="mesh", source="any",
                                                   destination="any", degree=3)]
    document["files"] = {"poles": "poles.csv"}
    document["mesh"] = {"max_repeaters": 2, "parent_candidates": 1, "corridor_m": 10,
        "poles": {"profile_column": "device_profile", "format": "csv"}}
    project.scenario_path.write_text(tomlkit.dumps(document))
    (project.path / "poles.csv").write_text("pole_id,device_profile,x,y,mount_height_m\np,relay,500100,7200000,7\nfar,relay,503000,7200000,7\n")
    project.sync()
    assert project.build()["valid"]
    assert project.activate()["valid"]
    geo = Geo(scenario, poles, [(('root', 'p'), 1), (('p', 'a'), 1), (('p', 'b'), 1)])
    async def pool(**kwargs):
        return geo
    runtime.get_geo_pool = pool
    return store, api, runtime, project, geo


def prepare(project):
    assert project.mesh.add_repeaters(geo_base_url="http://features.test")["valid"]
    report = project.mesh.build_candidate_edges()
    assert report["valid"] and report["candidate_edges"]
    # Final metrics can prefer direct links even when construction selected a pole.
    return [{"src": edge["src"], "dst": edge["dst"],
             "metric": 10.0 if "p:d0:i0" in (edge["src"], edge["dst"]) else 1.0}
            for edge in report["candidate_edges"]]


def test_mesh_metrics_solve_prune_and_cold_reopen(mesh_project, monkeypatch):
    store, api, runtime, project, _ = mesh_project
    original = {name: (project.path / name).read_bytes() for name in ("scenario.toml", "poles.csv")}
    assert project.mesh.compute_metrics(edge_metrics=[])["issues"][0]["code"] == "candidate_graph_missing"
    assert project.mesh.get_result()["issues"][0]["code"] == "result_missing"
    costs = prepare(project)
    assert project.mesh.remove_unused_repeaters()["issues"][0]["code"] == "solution_missing"
    assert not project.status()["operations"]["mesh.remove_unused_repeaters"]["ready"]
    partial = project.mesh.compute_metrics(edge_metrics=costs[:1])
    assert partial["valid"] and not partial["complete"]
    assert project.mesh.solve()["issues"][0]["code"] == "metrics_incomplete"
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert project.mesh.get_metrics() == partial
    assert project.mesh.compute_metrics(edge_metrics=costs)["complete"]
    solved = project.mesh.solve()
    assert solved["valid"], solved
    assert solved["mesh_network"]["phase"] == "solved"
    assert solved["mesh_network"]["selected_repeaters"] == ["p"]
    assert solved["mesh_network"]["used_repeaters"] == []
    assert project.graph.get_result()["issues"][0]["code"] == "result_planner_mismatch"
    assert project.mesh.get_solution()["mesh_network"] == solved["mesh_network"]
    assert project.status()["operations"]["mesh.remove_unused_repeaters"]["ready"]
    pruned = project.mesh.remove_unused_repeaters()
    assert pruned["valid"], pruned
    assert pruned["mesh_network"]["phase"] == "pruned"
    assert pruned["mesh_network"]["removed_repeaters"] == ["p"]
    assert pruned["parameter_hash"] != solved["parameter_hash"]
    assert set(runtime.planning_planners[project.project_id].scenario.site_nodes) == {"root", "a", "b"}
    assert runtime.mesh_planners[project.project_id].graph is runtime.planning_planners[project.project_id]
    assert project.status()["saved_boundary"] == "mesh_pruned"
    saved = json.loads((project.path / "result.json").read_bytes())
    assert saved["project_run"]["planner"] == "mesh"
    assert saved["mesh_network"] == pruned["mesh_network"]
    assert project.mesh.save_result()["valid"]
    assert all((project.path / name).read_bytes() == value for name, value in original.items())
    def forbidden(*args, **kwargs):
        pytest.fail("Restoration and exact retries must not repeat search, pruning or solve")
    monkeypatch.setattr(MeshPlanner, "add_repeaters", forbidden)
    monkeypatch.setattr(MeshPlanner, "remove_unused_repeaters", forbidden)
    monkeypatch.setattr(GraphPlanner, "run_rpl", forbidden)
    retained = [{"src": edge["src"], "dst": edge["dst"], "metric": 1.0}
                for edge in project.mesh.get_candidate_edges()["candidate_edges"]]
    assert project.mesh.compute_metrics(edge_metrics=retained)["complete"]
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert runtime.mesh_planners[project.project_id].pruned
    assert project.mesh.solve()["reused"]
    assert project.mesh.remove_unused_repeaters()["reused"]
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert runtime.mesh_planners[project.project_id].pruned
    assert project.mesh.get_solution()["planned_nodes"] == pruned["planned_nodes"]
    assert project.mesh.solve()["reused"]
    project.close()
    assert not (store.root / project.project_id).exists()
    reopened = project._client.open_project(project.path, mode="new")
    reopened.sync()
    report = reopened.restore()
    assert report["valid"], report
    assert report["restored"]["result"]
    assert reopened.activate()["checkpoint_restored"]
    assert reopened.mesh.get_solution()["mesh_network"]["phase"] == "pruned"
    assert reopened.mesh.solve()["reused"]


def test_mesh_raw_feature_batches_and_solved_checkpoint(mesh_project, monkeypatch):
    _, _, runtime, project, geo = mesh_project
    prepare(project)
    offset = 0
    first = project.mesh.compute_metrics(geo_base_url="http://features.test", batch_size=2, batch_offset=offset)
    assert first["valid"]
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert project.mesh.get_metrics() == first
    report = first
    while not report["complete"]:
        offset = report["batch"]["next_offset"]
        report = project.mesh.compute_metrics(geo_base_url="http://features.test", batch_size=2, batch_offset=offset)
        assert report["valid"]
    solved = project.mesh.solve()
    assert solved["valid"]
    assert solved["mesh_network"]["used_repeaters"] == ["p"]
    assert (project.path / "outputs/features/index.json").exists() and geo.calls
    worker_disconnect(runtime)
    monkeypatch.setattr(GraphPlanner, "run_rpl", lambda *args, **kwargs: pytest.fail("Do not solve on activation"))
    assert project.activate()["checkpoint_restored"]
    assert project.mesh.get_solution()["mesh_network"] == solved["mesh_network"]
    assert project.mesh.solve()["reused"]


def test_mesh_pruning_failure_preserves_accepted_graph_and_result(mesh_project, monkeypatch):
    from app.project_runtime import execution
    store, _, runtime, project, _ = mesh_project
    project.mesh.compute_metrics(edge_metrics=prepare(project))
    assert project.mesh.solve()["valid"]
    graph = runtime.planning_planners[project.project_id]
    result = (project.path / "result.json").read_bytes()
    outputs = OperationOutputs(store, {"project_id": project.project_id, "project_path": project.project_path})
    checkpoint = outputs.checkpoint("planning")
    with monkeypatch.context() as patch:
        def fail(*args):
            raise OSError("result disk unavailable")
        patch.setattr(execution, "save_planning_result", fail)
        with pytest.raises(OutputDeliveryError) as caught:
            project.mesh.remove_unused_repeaters()
    assert caught.value.__cause__.response.status_code == 500
    assert runtime.planning_planners[project.project_id] is graph
    assert not runtime.mesh_planners[project.project_id].pruned
    assert outputs.checkpoint("planning") == checkpoint
    assert (project.path / "result.json").read_bytes() == result
    project.recover_operation(caught.value.operation_id)
    assert project.mesh.remove_unused_repeaters()["valid"]


def test_mesh_pruning_delivery_failure_recovers_without_pruning_again(mesh_project, monkeypatch):
    _, _, _, project, _ = mesh_project
    project.mesh.compute_metrics(edge_metrics=prepare(project))
    project.mesh.solve()
    download = project._outputs._download
    with monkeypatch.context() as patch:
        def fail(item, target):
            if item["role"] == "result":
                raise OSError("client disk unavailable")
            return download(item, target)
        patch.setattr(project._outputs, "_download", fail)
        with pytest.raises(OutputDeliveryError) as caught:
            project.mesh.remove_unused_repeaters()
    monkeypatch.setattr(MeshPlanner, "remove_unused_repeaters", lambda *args: pytest.fail("Do not prune during delivery recovery"))
    assert project.recover_operation(caught.value.operation_id)["mesh_network"]["phase"] == "pruned"
    assert json.loads((project.path / "result.json").read_bytes())["mesh_network"]["phase"] == "pruned"


def test_mesh_publication_failure_restores_previous_solved_boundary(mesh_project, monkeypatch):
    store, _, runtime, project, _ = mesh_project
    project.mesh.compute_metrics(edge_metrics=prepare(project))
    solved = project.mesh.solve()
    outputs = OperationOutputs(store, {"project_id": project.project_id, "project_path": project.project_path})
    accepted = outputs.checkpoint("planning")
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise OSError("publication journal unavailable")
        patch.setattr(OperationOutputs, "publish", fail)
        with pytest.raises(OutputDeliveryError) as caught:
            project.mesh.remove_unused_repeaters()
    assert outputs.checkpoint("planning") == accepted
    assert not project.recover_operation(caught.value.operation_id)["valid"]
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert not runtime.mesh_planners[project.project_id].pruned
    assert project.mesh.get_solution()["mesh_network"] == solved["mesh_network"]
    assert project.mesh.remove_unused_repeaters()["valid"]


def test_unpruned_mesh_restores_into_new_identity_without_search_or_solve(mesh_project, monkeypatch):
    _, _, _, project, _ = mesh_project
    project.mesh.compute_metrics(edge_metrics=prepare(project))
    solved = project.mesh.solve()
    project.close()
    restored = project._client.open_project(project.path, mode="new")
    restored.sync()
    def forbidden(*args, **kwargs):
        pytest.fail("Do not search or solve while restoring")
    monkeypatch.setattr(MeshPlanner, "add_repeaters", forbidden)
    monkeypatch.setattr(GraphPlanner, "run_rpl", forbidden)
    report = restored.restore()
    assert report["valid"], report
    assert restored.activate()["checkpoint_restored"]
    assert restored.mesh.get_solution()["mesh_network"] == solved["mesh_network"]
    assert restored.mesh.solve()["reused"]


def test_mesh_pruning_with_used_repeater_retains_it(mesh_project):
    _, _, _, project, _ = mesh_project
    prepare(project)
    report = project.mesh.compute_metrics(geo_base_url="http://features.test")
    assert report["valid"] and report["complete"]
    assert project.mesh.solve()["mesh_network"]["used_repeaters"] == ["p"]
    pruned = project.mesh.remove_unused_repeaters()
    assert pruned["valid"]
    assert pruned["mesh_network"]["used_repeaters"] == ["p"]
    assert pruned["mesh_network"]["removed_repeaters"] == []


def test_mesh_server_owns_direction_and_threshold_defaults(mesh_project):
    _, _, runtime, project, geo = mesh_project
    prepare(project)
    class AsymmetricGeo:
        async def get_features(self, tx, rx, **kwargs):
            pair = (geo.positions[tuple(tx)], geo.positions[tuple(rx)])
            return {"dist_m": 9.0 if pair == ("a", "root") else 1.0}
    async def pool(**kwargs):
        return AsymmetricGeo()
    runtime.get_geo_pool = pool
    report = project.mesh.compute_metrics(geo_base_url="http://asymmetric.test")
    assert report["valid"]
    graph = runtime.planning_planners[project.project_id]
    cost = next(value for (a, b), value in graph.edge_metrics.items()
                if {a, b} == {"root:d0:i0", "a:d0:i0"})
    assert cost == 9.0  # Maximum of the forward and reverse measurements.
    assert runtime.planning_runs[project.project_id].metric_requests[-1]["bidirectional"] is True
    solved = project.mesh.solve()
    assert solved["valid"]
    assert graph.last_max_edge_metric == runtime.mesh_planners[project.project_id].threshold == 2.0
    assert all(edge["metric"] <= 2.0 for edge in solved["planned_edges"])
    assert project.mesh.solve(max_edge_metric=10)["parameter_hash"] != solved["parameter_hash"]
    assert project.mesh.compute_metrics(geo_base_url="http://asymmetric.test", bidirectional=False)["valid"]
    assert runtime.planning_runs[project.project_id].metric_requests[-1]["bidirectional"] is False


def test_unsuccessful_batch_keeps_solved_checkpoint_and_failed_study(mesh_project, monkeypatch):
    _, _, runtime, project, _ = mesh_project
    costs = prepare(project)
    project.mesh.compute_metrics(edge_metrics=costs)
    assert project.mesh.solve()['valid']
    before = json.loads((project.path / 'result.json').read_text())
    graph = runtime.planning_planners[project.project_id]
    state = runtime.planning_runs[project.project_id]
    previous_steps = len(runtime.mesh_planners[project.project_id].steps)
    async def failed_study(engine, **kwargs):
        engine.steps.append({'step': len(engine.steps)+1, 'source': 'a:d0:i0',
            'kind': 'target_search', 'attempts': [], 'base_iteration': len(engine.iterations)-1,
            'applied_iteration': None, 'settings': {}, 'selected_destination': None})
        engine.tried.add('a:d0:i0')
        engine.expansion_status = 'stalled'
        return engine.to_result_dict()
    monkeypatch.setattr(MeshPlanner, 'add_repeaters', failed_study)
    report = project.mesh.add_repeaters(max_rounds=1, corridor_m=999,
        segment_threshold=2, geo_base_url='http://features.test')
    assert report['valid'], report
    assert runtime.planning_planners[project.project_id] is graph
    assert runtime.planning_runs[project.project_id] is state
    checkpoint = json.loads((project.path / 'outputs/planning/checkpoint.json').read_text())
    assert checkpoint['boundary'] == 'solution'
    assert checkpoint['execution']['solution_hash'] == before['project_run']['parameter_hash']
    assert len(runtime.mesh_planners[project.project_id].steps) == previous_steps + 1
    worker_disconnect(runtime)
    assert project.activate()['valid']
    assert project.status()['operations']['mesh.evaluate_paths']['ready']
    assert project.mesh.get_solution()['valid']
    assert project.mesh.evaluate_paths()['valid']
    assert len(runtime.mesh_planners[project.project_id].steps) == previous_steps + 1


@pytest.mark.parametrize("mesh_project", ["installed"], indirect=True)
def test_preserve_installed_forest(mesh_project):
    _, _, runtime, project, geo = mesh_project
    report = project.mesh.add_repeaters(preserve_planned_links=True, max_rounds=None,
                                        geo_base_url="http://features.test")
    assert report["valid"], report
    assert report["result"]["mesh_network"]["quality"]["needs_improvement"] == ["a:d0:i0"]
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    edges = project.mesh.build_candidate_edges()["candidate_edges"]
    assert len(edges) == 3
    installed = next(e for e in edges if e["dst"] == "a:d0:i0")
    assert installed["src"] == "root:d0:i0"
    costs = [dict(src=e["src"], dst=e["dst"], metric=4.0) for e in edges]
    assert project.mesh.compute_metrics(edge_metrics=costs)["complete"]
    result = project.mesh.solve(max_edge_metric=2)
    assert result["valid"], result
    saved = json.loads((project.path / "result.json").read_bytes())
    assert any(e.get("link_id") == "installed" for e in saved["candidate_edges"])
    assert {n["node_id"] for n in result["planned_nodes"]} == {"root:d0:i0", "a:d0:i0"}
    assert project.mesh.remove_unused_repeaters()["valid"]
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert len(project.mesh.get_solution()["planned_edges"]) == 1


@pytest.mark.parametrize("mesh_project", ["installed_rules"], indirect=True)
def test_protected_expansion_builds_rules_after_reopen(mesh_project):
    _, _, runtime, project, _ = mesh_project
    assert project.mesh.add_repeaters(preserve_planned_links=True, max_rounds=None,
                                      geo_base_url="http://features.test")["valid"]
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    edges = project.mesh.build_candidate_edges(preserve_existing=True)["candidate_edges"]
    def pair(e):
        return frozenset((e["src"].split(":")[0], e["dst"].split(":")[0]))
    pairs = {pair(e) for e in edges}
    assert len(pairs) == len(edges)
    assert all(frozenset(ends) in pairs for ends in (("root","a"), ("root","p"), ("p","b"),
                                                     ("root","b"), ("p","a")))
    costs = [dict(src=e["src"], dst=e["dst"], metric=4.0 if pair(e) == {"root", "a"} else 1.0)
             for e in edges]
    assert project.mesh.compute_metrics(edge_metrics=costs)["complete"]
    result = project.mesh.solve(max_edge_metric=2)
    assert result["valid"], result
    assert project.mesh.remove_unused_repeaters()["valid"]
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert {pair(e) for e in project.mesh.get_solution()["planned_edges"]} == {
        frozenset(("root", "a")), frozenset(("root", "b"))}
