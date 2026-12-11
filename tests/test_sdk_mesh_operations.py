"""Headless SDK v2 uses only modern project Mesh operations."""
import asyncio
import json
import sqlite3
from threading import Event

import pytest
import requests

from cisei_lib.planners import MeshPlanner, GraphPlanner
from cisei_planning_sdk_v2 import OperationWaitTimeout, OutputDeliveryError
from test_project_storage import storage
from test_project_runtime import runtime_session
from test_project_mesh import mesh_project


def test_sdk_batches_retry_and_server_options(mesh_project, monkeypatch):
    _, _, _, project, _ = mesh_project
    dispatch = project._client._worker_request
    paths = []
    def modern(method, path, **kwargs):
        paths.append(path)
        assert path.startswith(f"/projects/{project.project_id}/")
        assert not path.endswith("mesh/add_repeaters")
        return dispatch(method, path, **kwargs)
    monkeypatch.setattr(project._client, "_worker_request", modern)
    assert project.mesh.search_options()["fields"]["corridor_m"]["unit"] == "m"
    first = project.mesh.add_repeaters(max_rounds=2, max_repeaters=0,
        retry_configs=[{"max_repeaters": 2}], geo_base_url="http://features.test", poll_interval=.01)
    assert first["valid"] and first["expansion_status"] == "paused"
    second = project.mesh.add_repeaters(max_rounds=2, geo_base_url="http://features.test", poll_interval=.01)
    assert second["valid"] and second["expansion_status"] == "complete"
    saved = json.loads((project.path / "outputs/mesh_preparation.json").read_text())
    assert len(saved["mesh_network"]["steps"]) == 4
    assert (project.path / "outputs/features/index.json").exists()
    assert project.mesh.path_options()
    assert project.mesh.path_options("a:d0:i0")
    assert paths


def test_sdk_proposal_apply_delivers_without_reexecution(mesh_project, monkeypatch):
    _, _, _, project, _ = mesh_project
    assert project.mesh.add_repeaters(geo_base_url="http://features.test", poll_interval=.01)["valid"]
    report = project.mesh.propose_link("a:d0:i0", "p:d0:i0", geo_base_url="http://features.test", poll_interval=.01)
    assert report["can_apply"]
    state = project.mesh.get_proposal()
    assert state["state"] == "awaiting_decision"
    assert (project.path / state["artifact"]).exists()
    with pytest.raises(requests.HTTPError) as caught:
        project.mesh.add_repeaters(wait=False)
    assert caught.value.response.status_code == 409
    def forbidden(*a, **kw):
        pytest.fail("Applying a saved proposal must not repeat search or solve")
    monkeypatch.setattr(MeshPlanner, "improve_path", forbidden)
    monkeypatch.setattr(GraphPlanner, "run_rpl", forbidden)
    assert project.mesh.apply_proposal(report["proposal_id"])["valid"]
    assert json.loads((project.path / "outputs/mesh/proposal.json").read_text())["state"] == "applied"


def test_sdk_discard_and_proposal_inspection_need_no_worker(mesh_project, monkeypatch):
    _, _, _, project, _ = mesh_project
    project.mesh.add_repeaters(geo_base_url="http://features.test", poll_interval=.01)
    proposed = project.mesh.propose_link("a:d0:i0", "p:d0:i0", geo_base_url="http://features.test", poll_interval=.01)
    (project.path / "outputs/mesh/proposal.json").unlink()
    def forbidden(*a, **kw):
        pytest.fail("Storage inspection/discard must not contact a worker")
    monkeypatch.setattr(project._client, "_worker_request", forbidden)
    assert project.mesh.get_proposal()["state"] == "awaiting_decision"
    assert (project.path / "outputs/mesh/proposal.json").exists()
    assert project.mesh.discard_proposal(proposed["proposal_id"])["valid"]
    assert project.mesh.get_proposal()["state"] == "discarded"


def test_sdk_timeout_progress_and_recovery_do_not_cancel_job(mesh_project, monkeypatch):
    _, _, _, project, geo = mesh_project
    get_features = geo.get_features
    entered = Event()
    async def slow(*a, **kw):
        entered.set()
        await asyncio.sleep(.15)
        return await get_features(*a, **kw)
    monkeypatch.setattr(geo, "get_features", slow)
    progress = []
    with pytest.raises(OperationWaitTimeout) as caught:
        project.mesh.add_repeaters(max_rounds=1, geo_base_url="http://features.test",
            on_progress=progress.append, poll_interval=.01, timeout=0)
    operation_id = caught.value.operation_id
    assert progress and progress[0]["operation_id"] == operation_id
    assert entered.wait(3)
    report = project.mesh.wait_operation(operation_id, on_progress=progress.append, poll_interval=.01, timeout=10)
    assert report["valid"] and report["rounds_completed"] == 1
    assert (project.path / "outputs/planning/checkpoint.json").exists()
    assert project.mesh.get_operation(operation_id) == report


def test_sdk_async_acknowledgement_and_save_failure_recovery(mesh_project, monkeypatch):
    _, _, _, project, _ = mesh_project
    ack = project.mesh.add_repeaters(max_rounds=1, wait=False, geo_base_url="http://features.test")
    assert ack["state"] == "running" and "valid" not in ack
    with sqlite3.connect(project.path / ".outputs/delivery.sqlite") as journal:
        assert journal.execute("SELECT complete FROM operations WHERE id=?", (ack["operation_id"],)).fetchone() == (0,)
    download = project._outputs._download
    with monkeypatch.context() as patch:
        def fail(item, target):
            if item["role"] == "mesh_preparation":
                raise OSError("local disk unavailable")
            return download(item, target)
        patch.setattr(project._outputs, "_download", fail)
        with pytest.raises(OutputDeliveryError) as caught:
            project.mesh.wait_operation(ack["operation_id"], poll_interval=.01, timeout=10)
    assert caught.value.operation_id == ack["operation_id"]
    monkeypatch.setattr(MeshPlanner, "add_repeaters", lambda *a, **kw: pytest.fail("Never rerun during recovery"))
    assert project.recover_operation(ack["operation_id"])["valid"]
    assert (project.path / "outputs/mesh_preparation.json").exists()


def test_sdk_lost_scheduling_response_recovers_existing_job(mesh_project, monkeypatch):
    _, _, _, project, _ = mesh_project
    dispatch = project._client._worker_request
    def lost(method, path, **kwargs):
        dispatch(method, path, **kwargs)
        raise requests.ConnectionError("response lost")
    with monkeypatch.context() as patch:
        patch.setattr(project._client, "_worker_request", lost)
        with pytest.raises(OutputDeliveryError) as caught:
            project.mesh.add_repeaters(max_rounds=1, wait=False, geo_base_url="http://features.test")
    report = project.mesh.wait_operation(caught.value.operation_id, poll_interval=.01, timeout=10)
    assert report["valid"] and report["rounds_completed"] == 1


def test_sdk_reopen_preserves_proposal_inspection_and_decision(mesh_project, monkeypatch):
    _, _, _, project, _ = mesh_project
    project.mesh.add_repeaters(geo_base_url="http://features.test", poll_interval=.01)
    proposed = project.mesh.propose_link("a:d0:i0", "p:d0:i0", geo_base_url="http://features.test", poll_interval=.01)
    project.close()
    reopened = project._client.open_project(project.path, mode="new")
    reopened.sync()
    assert reopened.restore()["valid"]
    state = reopened.mesh.get_proposal()
    assert state["state"] == "awaiting_decision"
    assert state["publication_operation_id"] != proposed["proposal_id"]
    assert reopened.activate()["valid"]
    assert reopened.mesh.discard_proposal(proposed["proposal_id"])["valid"]


@pytest.mark.parametrize("options", [{"checkpoint": {}}, {"round": 1}, {"max_repeaters": 100}])
def test_sdk_server_rejects_legacy_or_invalid_search_controls(mesh_project, options):
    _, _, _, project, _ = mesh_project
    with pytest.raises(requests.HTTPError) as caught:
        project.mesh.add_repeaters(wait=False, **options)
    assert caught.value.response.status_code == 422


def test_sdk_invalid_wait_controls_do_not_dispatch_work(mesh_project, monkeypatch):
    _, _, _, project, _ = mesh_project
    monkeypatch.setattr(project._client, "_worker_request", lambda *a, **kw: pytest.fail("No job should be dispatched"))
    for settings in ({"poll_interval": 0}, {"timeout": -1}, {"on_progress": 1}):
        with pytest.raises((TypeError, ValueError)):
            project.mesh.add_repeaters(**settings)


def test_exhausted_configuration_is_remembered_across_switch_and_reopen(mesh_project):
    from test_project_runtime import worker_disconnect
    _, _, runtime, project, _ = mesh_project
    settings = dict(max_repeaters=0, parent_candidates=1, corridor_m=10,
                    segment_threshold=2.0, geo_base_url='http://features.test', poll_interval=.01)
    first = project.mesh.add_repeaters(**settings)
    assert first['expansion_status'] == 'stalled' and first['rounds_completed'] > 0
    other = project.mesh.add_repeaters(**{**settings, 'corridor_m':20})
    assert other['rounds_completed'] > 0
    repeated = project.mesh.add_repeaters(**settings)
    assert repeated['rounds_completed'] == 0 and repeated['expansion_status'] == 'stalled'
    history = json.loads((project.path / 'outputs/mesh_preparation.json').read_text())['mesh_network']
    assert history['expansion_tried']
    assert all('study_network_key' in step for step in history['steps'])
    worker_disconnect(runtime)
    assert project.activate()['valid']
    assert project.mesh.add_repeaters(**{**settings, 'max_rounds':1})['rounds_completed'] == 0


def test_successful_connection_still_reenables_failed_sources(mesh_project):
    _, _, _, project, _ = mesh_project
    settings = dict(max_repeaters=0, parent_candidates=1, corridor_m=10,
                    segment_threshold=2.0, geo_base_url='http://features.test', poll_interval=.01)
    assert project.mesh.add_repeaters(**settings)['expansion_status'] == 'stalled'
    connected = project.mesh.add_repeaters(**{**settings, 'max_repeaters':2, 'max_rounds':1})
    assert connected['rounds_completed'] == 1
    # An accepted connection creates a new network state. Old failures are not
    # reused against it even when returning to the original configuration.
    again = project.mesh.add_repeaters(**{**settings, 'max_rounds':1})
    assert again['rounds_completed'] == 1
