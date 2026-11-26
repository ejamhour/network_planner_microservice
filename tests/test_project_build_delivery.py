"""A successful SDK build includes a verified local compiled scenario."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import json
from pathlib import Path
import shutil
from threading import Event
from uuid import uuid4

import pytest
import requests
import tomlkit

from cisei_lib.project_io.operation_execution import OperationExecution
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io import project_build, project_operations
from cisei_planning_sdk_v2 import OutputDeliveryError
from test_project_storage import storage, sdk_for


@pytest.fixture
def project(storage, tmp_path):
    store, api = storage
    client = sdk_for(tmp_path / "client", api)
    opened = client.open_project(client.workspace / "projects/graph")
    example = Path(__file__).resolve().parents[1] / "examples/projects/graph_planner_wisun"
    document = tomlkit.parse((example / "scenario.toml").read_text(encoding="utf-8"))
    filename = document["instances"].pop("source")
    document["files"] = {"nodes": filename}
    opened.scenario_path.write_text(tomlkit.dumps(document), encoding="utf-8")
    shutil.copyfile(example / filename, opened.path / filename)
    opened.sync()
    return store, api, opened


def count_compilations(monkeypatch):
    original = project_operations.build_scenario
    calls = []
    def counted(*args, **kwargs):
        calls.append(kwargs["input_identity"])
        return original(*args, **kwargs)
    monkeypatch.setattr(project_operations, "build_scenario", counted)
    return calls


def test_build_saves_exact_server_bytes_and_receipt_before_return(project):
    store, _, opened = project
    source = opened.scenario_path.read_bytes()
    report = opened.build()
    assert report["valid"]
    local = opened.path / "compiled_scenario.json"
    server = store.root / opened.project_id / "workspace" / opened.project_path / local.name
    assert local.read_bytes() == server.read_bytes()
    compiled = json.loads(local.read_bytes())
    assert compiled["build_report"]["inputs"]["input_hash"] == report["input_hash"]
    with opened._outputs._journal() as journal:
        row = journal.execute("SELECT response, complete FROM operations WHERE project=?", (opened.project_id,)).fetchone()
    assert row[1] == 1
    inventory = json.loads(row[0])["outputs"]
    assert inventory["files"][0]["path"] == "compiled_scenario.json"
    assert inventory["input_revision"] == report["input_revision"]
    assert opened.scenario_path.read_bytes() == source


def test_repeated_id_replays_original_after_input_sync(project, monkeypatch):
    store, api, opened = project
    calls = count_compilations(monkeypatch)
    op = uuid4().hex
    headers = {"X-Project-Token": opened._recovery_token, "X-Operation-ID": op}
    url = f"/projects/{opened.project_id}/build"
    first = api.post(url, headers=headers).json()
    opened.scenario_path.write_text("[broken", encoding="utf-8")
    opened.sync(files=[])
    assert api.post(url, headers=headers).json() == first
    assert len(calls) == 1
    assert opened.recover_operation(op)["input_revision"] == 1
    assert (opened.path / "compiled_scenario.json").is_file()
    # New ID means new work and sees the newly synchronized invalid revision.
    assert not opened.build()["valid"]
    assert len(calls) == 2


def test_lost_response_recovery_survives_new_sdk_handle(project, monkeypatch):
    _, api, opened = project
    calls = count_compilations(monkeypatch)
    original = opened._client._request
    def lose(method, path, **kwargs):
        result = original(method, path, **kwargs)
        if path.endswith("/build"):
            raise requests.ConnectionError("lost response after server completion")
        return result
    monkeypatch.setattr(opened._client, "_request", lose)
    with pytest.raises(OutputDeliveryError) as caught:
        opened.build()
    assert not (opened.path / "compiled_scenario.json").exists()
    resumed = sdk_for(opened._client.workspace, api).open_project(opened.path, mode="resume")
    assert resumed.recover_operation(caught.value.operation_id)["valid"]
    assert (opened.path / "compiled_scenario.json").is_file()
    assert len(calls) == 1


def test_failed_local_save_preserves_previous_and_recovers_without_build(project, monkeypatch):
    store, _, opened = project
    calls = count_compilations(monkeypatch)
    assert opened.build()["valid"]
    local = opened.path / "compiled_scenario.json"
    previous = local.read_bytes()
    opened.scenario_path.write_text(opened.scenario_path.read_text() + "\n# revised inputs\n", encoding="utf-8")
    opened.sync()
    from cisei_planning_sdk_v2 import output_delivery
    original = output_delivery.os.replace
    def fail(source, destination):
        if Path(destination) == local:
            raise OSError("local disk full")
        return original(source, destination)
    with monkeypatch.context() as patch:
        patch.setattr(output_delivery.os, "replace", fail)
        with pytest.raises(OutputDeliveryError) as caught:
            opened.build()
    assert local.read_bytes() == previous
    assert len(calls) == 2
    assert caught.value.report["valid"]
    assert opened.recover_operation(caught.value.operation_id)["valid"]
    server = store.root / opened.project_id / "workspace" / opened.project_path / local.name
    assert local.read_bytes() == server.read_bytes() != previous
    assert len(calls) == 2


def test_invalid_build_reports_no_new_artifact_and_preserves_last_local(project):
    _, _, opened = project
    assert opened.build()["valid"]
    previous = (opened.path / "compiled_scenario.json").read_bytes()
    opened.scenario_path.write_text("[broken", encoding="utf-8")
    opened.sync(files=[])
    report = opened.build()
    assert not report["valid"] and report["issues"]
    with opened._outputs._journal() as journal:
        records = journal.execute("SELECT response, complete FROM operations WHERE project=?", (opened.project_id,)).fetchall()
    failed = next((json.loads(response), complete) for response, complete in records if not json.loads(response)["data"]["valid"])
    assert failed[0]["outputs"]["files"] == [] and failed[1] == 1
    assert (opened.path / "compiled_scenario.json").read_bytes() == previous


def test_concurrent_same_id_returns_running_and_does_not_compile_twice(project, monkeypatch):
    _, api, opened = project
    entered, release = Event(), Event()
    original = project_build._report_for_inputs
    def pause(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(*args, **kwargs)
    monkeypatch.setattr(project_build, "_report_for_inputs", pause)
    op = uuid4().hex
    url = f"/projects/{opened.project_id}/build"
    headers = {"X-Project-Token": opened._recovery_token, "X-Operation-ID": op}
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(api.post, url, headers=headers)
        try:
            assert entered.wait(10)
            retry = api.post(url, headers=headers)
            assert retry.status_code == 409
            assert retry.json()["detail"]["code"] == "operation_in_progress"
            assert opened.recover_operation(op) == {"state": "running"}
        finally:
            release.set()
        completed = future.result(timeout=10)
    assert completed.status_code == 200
    assert api.post(url, headers=headers).json() == completed.json()


def test_technical_publication_failure_is_recorded_and_not_reexecuted(project, monkeypatch):
    store, api, opened = project
    calls = count_compilations(monkeypatch)
    def fail(*args, **kwargs):
        raise OSError("private server path must not leak")
    with monkeypatch.context() as patch:
        patch.setattr(OperationOutputs, "publish", fail)
        with pytest.raises(OutputDeliveryError) as caught:
            opened.build()
    op = caught.value.operation_id
    status = api.get(f"/projects/{opened.project_id}/operations/{op}", headers={"X-Project-Token": opened._recovery_token}).json()
    assert status["data"]["state"] == "failed"
    assert "private server path" not in json.dumps(status)
    assert not opened.recover_operation(op)["valid"]
    repeat = api.post(f"/projects/{opened.project_id}/build", headers={"X-Project-Token": opened._recovery_token, "X-Operation-ID": op})
    assert repeat.status_code == 409 and repeat.json()["detail"]["code"] == "operation_failed"
    assert len(calls) == 1
    assert not (opened.path / "compiled_scenario.json").exists()


def test_operation_conflict_and_invalid_id_are_rejected_before_compiling(project, monkeypatch):
    store, api, opened = project
    calls = count_compilations(monkeypatch)
    outputs = OperationOutputs(store, {"project_id": opened.project_id, "project_path": opened.project_path})
    op = uuid4().hex
    OperationExecution(outputs).begin(op, {"method": "POST", "path": "/different-operation"})
    for operation_id, status, code in [(op, 409, "operation_conflict"), ("bad", 422, None)]:
        result = api.post(f"/projects/{opened.project_id}/build", headers={"X-Project-Token": opened._recovery_token, "X-Operation-ID": operation_id})
        assert result.status_code == status
        if code:
            assert result.json()["detail"]["code"] == code
    assert not calls


def test_sync_cannot_change_revision_between_compilation_and_publication(project, monkeypatch):
    from app import routes_projects
    _, _, opened = project
    publishing, release, syncing = Event(), Event(), Event()
    original_publish, original_sync = OperationOutputs.publish, routes_projects.sync_archive
    def pause_publish(*args, **kwargs):
        publishing.set()
        assert release.wait(10)
        return original_publish(*args, **kwargs)
    def enter_sync(*args, **kwargs):
        syncing.set()
        return original_sync(*args, **kwargs)
    monkeypatch.setattr(OperationOutputs, "publish", pause_publish)
    monkeypatch.setattr(routes_projects, "sync_archive", enter_sync)
    with ThreadPoolExecutor(max_workers=2) as pool:
        building = pool.submit(opened.build)
        try:
            assert publishing.wait(10)
            opened.scenario_path.write_text(opened.scenario_path.read_text() + "\n# next revision\n", encoding="utf-8")
            uploading = pool.submit(opened.sync)
            assert syncing.wait(10)
            with pytest.raises(TimeoutError):
                uploading.result(timeout=.2)
        finally:
            release.set()
        built, uploaded = building.result(timeout=10), uploading.result(timeout=10)
    assert built["input_revision"] == 1 and uploaded["input_revision"] == 2
    compiled = json.loads((opened.path / "compiled_scenario.json").read_bytes())
    assert compiled["build_report"]["inputs"]["input_hash"] == built["input_hash"] != uploaded["input_hash"]
