"""Explicit deletion preserves recoverability and never collects output files."""
import json
from uuid import uuid4

import pytest
import requests

from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.operation_execution import OperationExecution
from cisei_lib.project_io.project_close import close_requirements, prepare_close, CloseBlocked
from cisei_lib.project_io.project_store import ProjectNotFound
from cisei_planning_sdk_v2 import OutputDeliveryError
from cisei_planning_sdk_v2.project import ProjectChoiceRequired
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session, graph_project, worker_disconnect
from test_project_graph import costs


def test_explicit_close_deletes_server_only_and_reopens_from_local(runtime_session, tmp_path, monkeypatch):
    store, api, runtime = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    project = graph_project(sdk, "graph")
    project.activate()
    candidates = project.graph.build_candidate_edges()
    project.graph.compute_metrics(edge_metrics=costs(candidates)[:2])
    before = {path.relative_to(project.path): path.read_bytes() for path in project.path.rglob("*")
              if path.is_file() and not any(part.startswith(".") for part in path.relative_to(project.path).parts)}
    with monkeypatch.context() as patch:
        patch.setattr(project._outputs, "_download", lambda *args: pytest.fail("Close must never download"))
        assert project.close()["deleted"]
    assert not (store.root / project.project_id).exists()
    assert runtime.active_project is None and not runtime.feature_caches
    assert all((project.path / name).read_bytes() == value for name, value in before.items())
    assert json.loads((project.path / ".session.json").read_bytes())["state"] == "closed"
    with pytest.raises(ProjectChoiceRequired) as choice:
        sdk.open_project(project.path)
    assert choice.value.choices == ("new",)
    with pytest.raises(FileNotFoundError, match="explicitly closed"):
        sdk.open_project(project.path, mode="resume")
    with pytest.raises(ProjectNotFound):
        store.resume(project.project_id, project._recovery_token)
    reopened = sdk.open_project(project.path, mode="new")
    reopened.sync()
    assert reopened.restore()["restored"]["planning"]
    assert reopened.activate()["checkpoint_restored"]
    assert not reopened.graph.get_metrics()["complete"]


def test_pending_delivery_blocks_close_until_recovery(runtime_session, tmp_path, monkeypatch):
    store, api, _ = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "graph")
    project.activate()
    with monkeypatch.context() as patch:
        patch.setattr(project._outputs, "_download", lambda *args: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OutputDeliveryError) as caught:
            project.graph.build_candidate_edges()
    with pytest.raises(OutputDeliveryError) as blocked:
        project.close()
    assert blocked.value.operation_id == caught.value.operation_id
    assert (store.root / project.project_id).is_dir()
    assert project.recover_operation(caught.value.operation_id)["valid"]
    assert project.close()["deleted"]


@pytest.mark.parametrize("kind", ["missing_output", "changed_input", "missing_receipt"])
def test_local_recovery_damage_blocks_deletion(runtime_session, tmp_path, kind):
    store, api, _ = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "graph")
    if kind == "missing_output":
        (project.path / "compiled_scenario.json").unlink()
    elif kind == "changed_input":
        project.scenario_path.write_text(project.scenario_path.read_text() + "\n# edited\n")
    else:
        with project._outputs._journal() as journal:
            journal.execute("DELETE FROM operations")
    with pytest.raises((OutputDeliveryError, ValueError)):
        project.close()
    assert (store.root / project.project_id).is_dir()


def test_lost_close_response_is_authenticated_and_idempotent(runtime_session, tmp_path, monkeypatch):
    store, api, _ = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    project = graph_project(sdk, "graph")
    dispatch = sdk._worker_request
    def lost(method, path, **kwargs):
        result = dispatch(method, path, **kwargs)
        if path.endswith("/close"):
            raise requests.ConnectionError("reply lost after deletion")
        return result
    with monkeypatch.context() as patch:
        patch.setattr(sdk, "_worker_request", lost)
        with pytest.raises(requests.ConnectionError):
            project.close()
    assert not (store.root / project.project_id).exists()
    assert json.loads((project.path / ".session.json").read_bytes()).get("state") != "closed"
    with pytest.raises(requests.HTTPError) as denied:
        sdk._request("get", f"/projects/{project.project_id}/close-requirements", headers={"X-Project-Token": "wrong"})
    assert denied.value.response.status_code == 403
    assert project.close()["deleted"]
    assert project.close()["deleted"]
    other = graph_project(sdk, "other")
    other.activate()
    assert project.close()["deleted"]
    assert other.status()["active"]


def test_deletion_failure_fences_normal_access_and_can_retry(runtime_session, tmp_path, monkeypatch):
    from cisei_lib.project_io import project_close
    store, api, runtime = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "graph")
    project.activate()
    with monkeypatch.context() as patch:
        patch.setattr(project_close.shutil, "rmtree", lambda *args: (_ for _ in ()).throw(OSError("busy file")))
        with pytest.raises(requests.HTTPError) as caught:
            project.close()
    assert caught.value.response.status_code == 503
    assert (store.root / project.project_id).exists() and runtime.project_cleanup_pending
    with pytest.raises(ProjectNotFound):
        store.resume(project.project_id, project._recovery_token)
    assert project.close()["deleted"]
    assert not (store.root / project.project_id).exists() and runtime.active_project is None


def test_changed_inventory_and_unfinished_operations_block_close(runtime_session, tmp_path):
    store, api, _ = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "graph")
    identity = store.resume(project.project_id, project._recovery_token)
    inventory = close_requirements(store, identity)
    outputs = OperationOutputs(store, identity)
    outputs.publish(uuid4().hex, {"extra": True}, {}, [],
                    input_revision=inventory["input_revision"], input_hash=inventory["input_hash"])
    with pytest.raises(CloseBlocked) as changed:
        prepare_close(store, identity, inventory["inventory_sha256"])
    assert changed.value.code == "close_inventory_changed"
    operation = uuid4().hex
    OperationExecution(outputs).begin(operation, {"running": True})
    status = project.status(include_runtime=False)
    assert status["operations"]["close"]["requires"][0]["code"] == "project_busy"
    with pytest.raises(requests.HTTPError) as busy:
        project.close()
    assert busy.value.response.json()["detail"]["code"] == "project_busy"
    assert (store.root / project.project_id).is_dir()


def test_disconnect_preserves_project_and_empty_project_can_close(runtime_session, tmp_path):
    store, api, runtime = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    project = graph_project(sdk, "graph")
    project.activate()
    worker_disconnect(runtime)
    assert (store.root / project.project_id).is_dir()
    assert sdk.open_project(project.path, mode="resume").activate()["valid"]
    assert project.close()["deleted"]
    empty = sdk.open_project(sdk.workspace / "projects/empty")
    assert empty.close()["deleted"]
    assert not (store.root / empty.project_id).exists()


def test_local_session_write_failure_after_deletion_is_retryable(runtime_session, tmp_path, monkeypatch):
    import cisei_planning_sdk_v2.project as project_module
    store, api, _ = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "graph")
    with monkeypatch.context() as patch:
        def unavailable(*args):
            raise OSError("local metadata disk unavailable")
        patch.setattr(project_module, "_save_session", unavailable)
        with pytest.raises(OSError, match="metadata disk"):
            project.close()
    assert not (store.root / project.project_id).exists()
    assert project.close()["deleted"]
    assert json.loads((project.path / ".session.json").read_bytes())["state"] == "closed"


@pytest.mark.parametrize("kind", ["graph", "cell"])
def test_cached_solve_after_metrics_rebuild_remains_cold_restorable(runtime_session, tmp_path, monkeypatch, kind):
    from cisei_lib.planners import GraphPlanner, CellPlanner
    from test_placement_output import make_project
    _, api, runtime = runtime_session
    sdk = sdk_for(tmp_path / "client", api)
    project = graph_project(sdk, "graph") if kind == "graph" else make_project(sdk)[0]
    project.activate()
    planner = getattr(project, kind)
    candidates = planner.build_candidate_edges()
    planner.compute_metrics(edge_metrics=costs(candidates))
    solved = planner.solve()
    planner.compute_metrics(edge_metrics=costs(candidates))
    assert runtime.planning_planners[project.project_id].rpl is None
    def forbidden(*args, **kwargs):
        pytest.fail("An exact cached solve must not run the solver")
    monkeypatch.setattr(GraphPlanner, "run_rpl", forbidden)
    monkeypatch.setattr(CellPlanner, "run_rpl", forbidden)
    assert planner.solve()["reused"]
    assert runtime.planning_planners[project.project_id].rpl is not None
    assert project.close()["deleted"]
    restored = sdk.open_project(project.path, mode="new")
    restored.sync()
    report = restored.restore()
    assert report["valid"], report
    assert restored.activate()["checkpoint_restored"]
    assert getattr(restored, kind).get_solution()["planned_nodes"] == solved["planned_nodes"]
