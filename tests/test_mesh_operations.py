"""Server-only advanced Mesh contract: no UI and no new SDK wrappers required."""
import json
from time import monotonic, sleep
from uuid import uuid4

import pytest
import requests

from cisei_lib.planners import MeshPlanner, GraphPlanner
from test_project_storage import storage
from test_project_runtime import runtime_session, worker_disconnect
from test_project_mesh import mesh_project, prepare


def headers(project, operation_id=None):
    return {"X-Project-Token": project._recovery_token,
            **({"X-Operation-ID": operation_id} if operation_id else {})}


def start(project, suffix, body, operation_id=None):
    operation_id = operation_id or uuid4().hex
    response = project._client._worker_request("post", f"/projects/{project.project_id}/mesh/{suffix}",
        headers=headers(project, operation_id), json=body)
    assert response["data"]["operation_id"] == operation_id
    assert response["data"]["state"] == "running"
    return operation_id


def finish(project, operation_id):
    deadline = monotonic() + 20
    while monotonic() < deadline:
        envelope = project._client._request("get", f"/projects/{project.project_id}/operations/{operation_id}",
                                           headers=headers(project))
        if envelope["data"]["state"] != "running":
            assert envelope["data"]["state"] == "completed", envelope
            return project.recover_operation(operation_id)
        sleep(.02)
    pytest.fail("Mesh background operation did not complete")


def test_bounded_batches_continue_latest_and_restore_paused_state(mesh_project):
    _, _, runtime, project, _ = mesh_project
    operation_id = start(project, "expansions", {"max_rounds": 1, "geo_base_url": "http://features.test"})
    first = finish(project, operation_id)
    assert first["valid"], first
    assert first["rounds_completed"] == 1 and first["expansion_status"] == "paused"
    assert (project.path / "outputs/planning/checkpoint.json").exists()
    assert project.mesh.build_candidate_edges()["issues"][0]["code"] == "mesh_expansion_paused"
    worker_disconnect(runtime)
    activation = project.activate()
    assert activation["valid"], activation
    assert runtime.mesh_planners[project.project_id].expansion_status == "paused"
    second = finish(project, start(project, "expansions", {"max_rounds": 1, "geo_base_url": "http://features.test"}))
    assert second["valid"], second
    assert second["expansion_status"] == "complete" and len(second["result"]["mesh_network"]["steps"]) == 2
    assert project.mesh.build_candidate_edges()["valid"]


def test_automatic_retry_profiles_share_budget(mesh_project):
    _, _, _, project, _ = mesh_project
    first = finish(project, start(project, "expansions", {"max_rounds": 2,
        "geo_base_url": "http://features.test", "options": {"max_repeaters": 0},
        "retry_configs": [{"max_repeaters": 2}]}))
    assert first["valid"], first
    assert first["rounds_completed"] == 2 and first["expansion_status"] == "paused"
    second = finish(project, start(project, "expansions", {"max_rounds": 2, "geo_base_url": "http://features.test"}))
    assert second["valid"], second
    assert second["rounds_completed"] == 2 and second["expansion_status"] == "complete"


def proposal(project, node="a:d0:i0", parent="p:d0:i0"):
    return finish(project, start(project, "proposals", {"node_id": node,
        "parent_id": parent, "geo_base_url": "http://features.test", "options": {"max_repeaters": 2}}))


def test_proposal_blocks_mutations_and_apply_uses_saved_link(mesh_project, monkeypatch):
    _, _, runtime, project, _ = mesh_project
    prepare(project)
    report = proposal(project)
    assert report["valid"] and report["can_apply"], report
    proposal_id = report["proposal_id"]
    assert (project.path / f"outputs/mesh/proposals/{proposal_id}/proposal.json").exists()
    assert project.mesh.build_candidate_edges()["issues"][0]["code"] == "proposal_decision_required"
    for action in (project.sync, project.build):
        with pytest.raises(requests.HTTPError) as caught:
            action()
        assert caught.value.response.status_code == 409
    assert project.validate()["valid"]
    def forbidden(*args, **kwargs):
        pytest.fail("Approval must not repeat link planning or solving")
    monkeypatch.setattr(MeshPlanner, "improve_path", forbidden)
    monkeypatch.setattr(GraphPlanner, "run_rpl", forbidden)
    operation_id = uuid4().hex
    response = project._client._worker_request("post",
        f"/projects/{project.project_id}/mesh/proposals/{proposal_id}/apply", headers=headers(project, operation_id))
    applied = project._outputs.receive(response, operation_id=operation_id)
    assert applied["valid"] and applied["proposal_state"] == "applied", applied
    assert json.loads((project.path / "outputs/mesh/proposal.json").read_bytes())["state"] == "applied"
    assert runtime.mesh_planners[project.project_id].graph is runtime.planning_planners[project.project_id]
    replay = project._client._worker_request("post", f"/projects/{project.project_id}/mesh/proposals/{proposal_id}/apply",
        headers=headers(project, operation_id))
    assert replay == response


def test_discard_is_storage_only_and_keeps_network(mesh_project):
    _, _, runtime, project, _ = mesh_project
    prepare(project)
    before = runtime.planning_planners[project.project_id]
    report = proposal(project)
    assert report["can_apply"], report
    operation_id = uuid4().hex
    response = project._client._request("post",
        f"/projects/{project.project_id}/mesh/proposals/{report['proposal_id']}/discard", headers=headers(project, operation_id))
    assert project._outputs.receive(response, operation_id=operation_id)["proposal_state"] == "discarded"
    assert runtime.planning_planners[project.project_id] is before
    assert project.mesh.build_candidate_edges()["valid"]


def test_no_eligible_link_does_not_leave_pending_decision(mesh_project):
    _, _, _, project, _ = mesh_project
    prepare(project)
    report = proposal(project, parent="not-an-interface")
    assert not report["valid"]
    state = project._client._request("get", f"/projects/{project.project_id}/mesh/proposal", headers=headers(project))["data"]
    assert state["state"] == "none"


def test_paused_batch_reopens_under_new_server_identity(mesh_project, monkeypatch):
    _, _, runtime, project, _ = mesh_project
    report = finish(project, start(project, "expansions", {"max_rounds": 1, "geo_base_url": "http://features.test"}))
    assert report["expansion_status"] == "paused"
    project.close()
    reopened = project._client.open_project(project.path, mode="new")
    reopened.sync()
    with monkeypatch.context() as patch:
        patch.setattr(MeshPlanner, "add_repeaters", lambda *a, **k: pytest.fail("Do not search during restore"))
        restored = reopened.restore()
        assert restored["valid"], restored
        assert reopened.activate()["checkpoint_restored"]
    assert runtime.mesh_planners[reopened.project_id].expansion_status == "paused"
    assert finish(reopened, start(reopened, "expansions", {"max_rounds": 1, "geo_base_url": "http://features.test"}))["expansion_status"] == "complete"


@pytest.mark.parametrize("decision", ["pending", "discarded", "applied"])
def test_decision_and_artifacts_survive_close_and_restore(mesh_project, monkeypatch, decision):
    _, _, _, project, _ = mesh_project
    prepare(project)
    report = proposal(project)
    assert report["can_apply"], report
    proposal_id = report["proposal_id"]
    if decision != "pending":
        operation_id = uuid4().hex
        method = project._client._worker_request if decision == "applied" else project._client._request
        envelope = method("post", f"/projects/{project.project_id}/mesh/proposals/{proposal_id}/{'apply' if decision == 'applied' else 'discard'}",
                          headers=headers(project, operation_id))
        project._outputs.receive(envelope, operation_id=operation_id)
    project.close()
    reopened = project._client.open_project(project.path, mode="new")
    reopened.sync()
    monkeypatch.setattr(MeshPlanner, "improve_path", lambda *a, **k: pytest.fail("Do not search during restore/apply"))
    restored = reopened.restore()
    assert restored["valid"], restored
    assert restored["restored"]["proposal"]
    state = reopened._client._request("get", f"/projects/{reopened.project_id}/mesh/proposal", headers=headers(reopened))["data"]
    assert state["state"] == ("awaiting_decision" if decision == "pending" else decision)
    assert reopened.activate()["valid"]
    assert reopened.status()["pending_proposal"]["state"] == state["state"]
    if decision == "pending":
        assert not reopened.status()["operations"]["build"]["ready"]
        operation_id = uuid4().hex
        envelope = reopened._client._worker_request("post", f"/projects/{reopened.project_id}/mesh/proposals/{proposal_id}/apply",
            headers=headers(reopened, operation_id))
        assert reopened._outputs.receive(envelope, operation_id=operation_id)["valid"]


@pytest.mark.parametrize("recalculate", [False, True])
def test_improvement_uses_latest_solved_topology_not_construction(mesh_project, recalculate):
    _, _, runtime, project, _ = mesh_project
    costs = prepare(project)
    for edge in costs:
        edge["metric"] = 10 if {edge["src"], edge["dst"]} in (
            {"a:d0:i0", "p:d0:i0"}, {"b:d0:i0", "p:d0:i0"}) else 1
    project.mesh.compute_metrics(edge_metrics=costs)
    solved = project.mesh.solve()
    assert next(node["parent"] for node in solved["planned_nodes"] if node["site_id"] == "b") == "root:d0:i0"
    if recalculate:
        project.mesh.compute_metrics(edge_metrics=costs)
    report = proposal(project)
    assert report["can_apply"], report
    operation_id = uuid4().hex
    envelope = project._client._worker_request("post", f"/projects/{project.project_id}/mesh/proposals/{report['proposal_id']}/apply",
        headers=headers(project, operation_id))
    applied = project._outputs.receive(envelope, operation_id=operation_id)
    assert applied["valid"], applied
    nodes = {node["site_id"]: node for node in applied["result"]["planned_nodes"]}
    assert nodes["a"]["parent"] == "p:d0:i0"
    assert nodes["b"]["parent"] == "root:d0:i0"  # Keep the newer optimized connection.
    assert project.mesh.get_result()["issues"][0]["code"] == "result_network_outdated"


def test_running_job_has_progress_and_blocks_sync_build_and_second_job(mesh_project, monkeypatch):
    import asyncio
    from threading import Event
    _, _, _, project, geo = mesh_project
    entered, release = Event(), Event()
    original = geo.get_features
    async def delayed(*args, **kwargs):
        entered.set()
        await asyncio.to_thread(release.wait, 10)
        return await original(*args, **kwargs)
    monkeypatch.setattr(geo, "get_features", delayed)
    try:
        operation_id = start(project, "expansions", {"max_rounds": 1, "geo_base_url": "http://features.test"})
        assert entered.wait(5)
        state = project._client._request("get", f"/projects/{project.project_id}/operations/{operation_id}", headers=headers(project))["data"]
        assert state["state"] == "running" and state["report"]["stage"]
        assert project.status()["operation_running"]
        for action in (project.sync, project.build,
                       lambda: start(project, "expansions", {"max_rounds": 1})):
            with pytest.raises(requests.HTTPError) as caught:
                action()
            assert caught.value.response.status_code == 409
    finally:
        release.set()
    assert finish(project, operation_id)["valid"]


def test_abandoned_job_reconciles_without_rerunning(mesh_project, monkeypatch):
    from cisei_lib.project_io.operation_outputs import OperationOutputs
    from cisei_lib.project_io.operation_execution import OperationExecution
    store, _, _, project, _ = mesh_project
    outputs = OperationOutputs(store, {"project_id": project.project_id, "project_path": project.project_path})
    operation_id = uuid4().hex
    OperationExecution(outputs).begin(operation_id, {"mesh_job": True, "path": "abandoned"})
    monkeypatch.setattr(MeshPlanner, "add_repeaters", lambda *a, **k: pytest.fail("Do not replay an interrupted operation"))
    state = project._client._request("get", f"/projects/{project.project_id}/operations/{operation_id}", headers=headers(project))["data"]
    assert state["state"] == "failed"
    assert state["report"]["issues"][0]["code"] == "operation_interrupted"
    assert project.status(include_runtime=False)["operations"]["close"]["ready"] is False  # runtime not inspected, not permanently busy
    assert project.close()["deleted"]


def test_completed_batch_replay_does_not_start_another_round(mesh_project):
    _, _, _, project, _ = mesh_project
    operation_id = uuid4().hex
    body = {"max_rounds": 1, "geo_base_url": "http://features.test"}
    first = finish(project, start(project, "expansions", body, operation_id))
    replay = project._client._worker_request("post", f"/projects/{project.project_id}/mesh/expansions",
        json=body, headers=headers(project, operation_id))
    assert replay["data"] == first
    assert len(replay["data"]["result"]["mesh_network"]["steps"]) == 1


def test_unconnected_node_can_be_proposed_and_options_are_server_defined(mesh_project):
    _, _, _, project, _ = mesh_project
    finish(project, start(project, "expansions", {"max_rounds": 1, "geo_base_url": "http://features.test"}))
    options = project._client._worker_request("get", f"/projects/{project.project_id}/mesh/search-options", headers=headers(project))["data"]
    assert options["fields"]["corridor_m"]["unit"] == "m"
    assert options["fields"]["max_repeaters"]["maximum"] == 20
    assert options["effective"]["max_repeaters"] == 2
    parents = project._client._worker_request("get", f"/projects/{project.project_id}/mesh/path-options",
        params={"node_id": "b:d0:i0"}, headers=headers(project))["data"]
    assert "p:d0:i0" in {row["node_id"] for row in parents}
    report = proposal(project, node="b:d0:i0")
    assert report["can_apply"], report


@pytest.mark.parametrize("body", [
    {"options": {"unknown": 1}}, {"retry_configs": [{"max_repeaters": 100}]},
    {"max_rounds": 0}, {"checkpoint": {}}, {"round": 0}])
def test_job_options_reject_invalid_controls_and_round_selection(mesh_project, body):
    _, _, _, project, _ = mesh_project
    with pytest.raises(requests.HTTPError) as caught:
        start(project, "expansions", body)
    assert caught.value.response.status_code == 422


def test_retry_threshold_is_reported_without_changing_final_solve_default(mesh_project):
    _, _, runtime, project, _ = mesh_project
    report = finish(project, start(project, "expansions", {"max_rounds": 4,
        "geo_base_url": "http://features.test", "options": {"max_repeaters": 0},
        "retry_configs": [{"segment_threshold": 5}]}))
    assert report["valid"] and report["expansion_status"] == "complete", report
    assert report["issues"][0]["code"] == "retry_solve_threshold"
    steps = report["result"]["mesh_network"]["steps"]
    assert [step["retry_profile"] for step in steps] == [0, 0, 1, 1]
    assert steps[-1]["effective_options"]["segment_threshold"] == 5
    project.mesh.build_candidate_edges()
    project.mesh.compute_metrics(geo_base_url="http://features.test")
    solved = project.mesh.solve()
    assert solved["valid"]
    assert runtime.planning_planners[project.project_id].last_max_edge_metric == 2
    assert len(solved["mesh_network"]["unserved_interfaces"]) == 2
    assert not project.mesh.solve(max_edge_metric=5)["mesh_network"]["unserved_interfaces"]


def test_cancelled_worker_job_preserves_last_completed_round(mesh_project, monkeypatch):
    import asyncio
    from threading import Event
    _, _, runtime, project, geo = mesh_project
    first = finish(project, start(project, "expansions", {"max_rounds": 1, "geo_base_url": "http://features.test"}))
    entered = Event()
    async def wait_forever(*args, **kwargs):
        entered.set()
        await asyncio.sleep(60)
    monkeypatch.setattr(geo, "get_features", wait_forever)
    operation_id = start(project, "expansions", {"max_rounds": 1, "geo_base_url": "http://features.test"})
    assert entered.wait(5)
    task = runtime.mesh_progress[project.project_id]["task"]
    task.get_loop().call_soon_threadsafe(task.cancel)
    deadline = monotonic() + 5
    while monotonic() < deadline:
        state = project._client._request("get", f"/projects/{project.project_id}/operations/{operation_id}", headers=headers(project))["data"]
        if state["state"] != "running":
            break
        sleep(.02)
    assert state["state"] == "failed"
    assert state["report"]["issues"][0]["code"] == "operation_interrupted"
    assert len(runtime.mesh_planners[project.project_id].steps) == first["rounds_completed"]
    worker_disconnect(runtime)
    assert project.activate()["checkpoint_restored"]
    assert len(runtime.mesh_planners[project.project_id].steps) == 1


@pytest.mark.parametrize("decision", ["apply", "discard"])
def test_failed_decision_publication_keeps_proposal_pending(mesh_project, monkeypatch, decision):
    from cisei_lib.project_io.operation_outputs import OperationOutputs
    _, _, runtime, project, _ = mesh_project
    prepare(project)
    proposed = proposal(project)
    proposal_id = proposed["proposal_id"]
    graph = runtime.planning_planners[project.project_id]
    dispatch = project._client._worker_request if decision == "apply" else project._client._request
    operation_id = uuid4().hex
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise OSError("publication disk unavailable")
        patch.setattr(OperationOutputs, "publish", fail)
        with pytest.raises(requests.HTTPError) as caught:
            dispatch("post", f"/projects/{project.project_id}/mesh/proposals/{proposal_id}/{decision}",
                     headers=headers(project, operation_id))
    assert caught.value.response.status_code == 500
    assert runtime.planning_planners[project.project_id] is graph
    current = project._client._request("get", f"/projects/{project.project_id}/mesh/proposal", headers=headers(project))["data"]
    assert current["state"] == "awaiting_decision"
    project.recover_operation(operation_id)
    new_id = uuid4().hex
    response = dispatch("post", f"/projects/{project.project_id}/mesh/proposals/{proposal_id}/{decision}",
                        headers=headers(project, new_id))
    assert project._outputs.receive(response, operation_id=new_id)["valid"]


def test_input_sync_is_blocked_even_without_worker_memory(mesh_project):
    _, _, runtime, project, _ = mesh_project
    prepare(project)
    assert proposal(project)["can_apply"]
    worker_disconnect(runtime)
    for action in (project.sync, project.build):
        with pytest.raises(requests.HTTPError) as caught:
            action()
        assert caught.value.response.json()["detail"]["code"] == "proposal_decision_required"
