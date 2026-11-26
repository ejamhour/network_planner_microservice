"""Restoration rejects malformed input and recovers interrupted installations."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZipFile, ZIP_STORED

import pytest

from cisei_lib.project_io.operation_execution import OperationExecution
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.output_files import file_identity
from cisei_lib.project_io.restore_archive import MANIFEST
from cisei_lib.project_io.restore_commit import MARKER, begin_install
from cisei_planning_sdk_v2 import OutputDeliveryError
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session, graph_project
from test_project_graph import costs
from test_project_restore import new_remote, remove_server_copy


@pytest.fixture
def source_project(runtime_session, tmp_path):
    store, api, runtime = runtime_session
    old = graph_project(sdk_for(tmp_path / "client", api), "graph")
    old.activate()
    candidates = old.graph.build_candidate_edges()
    old.graph.compute_metrics(edge_metrics=costs(candidates))
    old.graph.solve()
    old.close()
    remove_server_copy(store, old)
    return store, api, runtime, old


def capture_upload(project, monkeypatch):
    def capture(method, path, **kwargs):
        assert path == "restore"
        kwargs["data"].seek(0)
        return kwargs["data"].read()
    with monkeypatch.context() as patch:
        patch.setattr(project._outputs, "request", capture)
        return project.restore()


def post_archive(api, project, data, operation_id=None):
    return api.post(f"/projects/{project.project_id}/restore", content=data,
        headers={"X-Project-Token": project._recovery_token, "X-Operation-ID": operation_id or uuid4().hex,
                 "Content-Type": "application/zip"})


def archive_members(data):
    with ZipFile(BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def pack(members):
    payload = BytesIO()
    with ZipFile(payload, "w", compression=ZIP_STORED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return payload.getvalue()


@pytest.mark.parametrize("change", ["extra_path", "hash", "private_path", "source_identity", "role_path"])
def test_malformed_restore_archive_never_installs_files(source_project, monkeypatch, change):
    store, api, _, old = source_project
    project = new_remote(api, old)
    members = archive_members(capture_upload(project, monkeypatch))
    manifest = json.loads(members[MANIFEST])
    if change == "extra_path":
        members["../escape"] = b"unexpected"
    elif change == "hash":
        name = next(name for name in members if name.startswith("objects/"))
        members[name] += b"corrupt"
    elif change == "source_identity":
        manifest["source_project_id"] = uuid4().hex
    else:
        item = manifest["checkpoints"]["planning"]["files"][0]
        item["path"] = ".session.json" if change == "private_path" else "outputs/unrelated.csv"
    members[MANIFEST] = json.dumps(manifest).encode()
    response = post_archive(api, project, pack(members))
    assert response.status_code == 422
    folder = store.root / project.project_id / "workspace" / project.project_path
    assert not (folder / "compiled_scenario.json").exists()


def test_archive_contains_no_credentials_and_request_replays(source_project, monkeypatch):
    store, api, _, old = source_project
    project = new_remote(api, old)
    data = capture_upload(project, monkeypatch)
    assert old._recovery_token.encode() not in data and project._recovery_token.encode() not in data
    members = archive_members(data)
    assert all(name == MANIFEST or name.startswith("objects/") for name in members)
    assert str(store.root) not in members[MANIFEST].decode()
    op = uuid4().hex
    first = post_archive(api, project, data, op)
    assert first.status_code == 200 and first.json()["data"]["valid"]
    from app.project_runtime import project_restore
    def forbidden(*args, **kwargs):
        pytest.fail("A repeated request must not validate/reinstall the project again")
    monkeypatch.setattr(project_restore, "_prepare_restore", forbidden)
    assert post_archive(api, project, data, op).json() == first.json()


@pytest.mark.parametrize("change", ["negative_cost", "wrong_stage"])
def test_semantically_invalid_checkpoint_is_checked_on_server(source_project, monkeypatch, change):
    store, api, _, old = source_project
    project = new_remote(api, old)
    members = archive_members(capture_upload(project, monkeypatch))
    manifest = json.loads(members[MANIFEST])
    descriptor = next(item for item in manifest["checkpoints"]["planning"]["files"] if item["role"] == "planning_checkpoint")
    original = descriptor["sha256"]
    document = json.loads(members["objects/" + original])
    if change == "negative_cost":
        document["metrics"][0]["metric"] = -1
    else:
        document["boundary"] = "candidates"
    content = json.dumps(document).encode()
    changed = sha256(content).hexdigest()
    members["objects/" + changed] = content
    for inventory in manifest["checkpoints"].values():
        for item in inventory["files"] + inventory.get("requires", []):
            if item["sha256"] == original:
                item.update(sha256=changed, size=len(content))
    manifest["objects"].append({"sha256": changed, "size": len(content)})
    members[MANIFEST] = json.dumps(manifest).encode()
    response = post_archive(api, project, pack(members))
    assert response.status_code == 200
    assert not response.json()["data"]["valid"]
    assert not (store.root / project.project_id / "workspace" / project.project_path / "compiled_scenario.json").exists()


def test_server_install_failure_rolls_back_and_explicit_retry_succeeds(source_project, monkeypatch):
    store, api, _, old = source_project
    project = new_remote(api, old)
    from app.project_runtime import project_restore
    copy = project_restore.copy_output_file
    def fail(source, target):
        if str(target).endswith("outputs/planning/checkpoint.json"):
            raise OSError("injected target storage failure")
        return copy(source, target)
    with monkeypatch.context() as patch:
        patch.setattr(project_restore, "copy_output_file", fail)
        with pytest.raises(OutputDeliveryError) as caught:
            project.restore()
    folder = store.root / project.project_id / "workspace" / project.project_path
    assert not (folder / "compiled_scenario.json").exists()
    assert not project.recover_operation(caught.value.operation_id)["valid"]
    assert project.restore()["valid"]


def test_interrupted_install_is_rolled_back_before_activation(source_project):
    store, api, _, old = source_project
    project = new_remote(api, old)
    identity = {"project_id": project.project_id, "project_path": project.project_path}
    outputs = OperationOutputs(store, identity)
    path = outputs.folder / "compiled_scenario.json"
    path.write_bytes(b"partial unpublished state")
    size, digest = file_identity(path)
    op = uuid4().hex
    OperationExecution(outputs).begin(op, {"method": "POST", "path": f"/projects/{project.project_id}/restore"})
    begin_install(outputs, op, [{"path": "compiled_scenario.json", "size": size, "sha256": digest}])
    report = project.activate()
    assert not report["valid"] and not path.exists()
    assert not (outputs.directory / MARKER).exists()
    assert OperationExecution(outputs).status(op)["data"]["state"] == "failed"
    assert project.restore()["valid"]


def test_committed_install_marker_does_not_remove_published_files(source_project):
    store, api, _, old = source_project
    project = new_remote(api, old)
    assert project.restore()["valid"]
    outputs = OperationOutputs(store, {"project_id": project.project_id, "project_path": project.project_path})
    publication = outputs.checkpoint("compiled")["outputs"]
    begin_install(outputs, publication["operation_id"], publication["files"])
    assert project.activate()["checkpoint_restored"]
    assert (outputs.folder / "compiled_scenario.json").is_file()
    assert not (outputs.directory / MARKER).exists()


def test_zero_cost_redundant_solution_is_restorable(runtime_session, tmp_path):
    store, api, _ = runtime_session
    old = graph_project(sdk_for(tmp_path / "client", api), "zero-cost")
    old.activate()
    candidates = old.graph.build_candidate_edges()
    old.graph.compute_metrics(edge_metrics=costs(candidates, value=0.0))
    solved = old.graph.solve(parent_set_size=2)
    old.close()
    remove_server_copy(store, old)
    project = new_remote(api, old)
    report = project.restore()
    assert report["valid"], report
    assert project.activate()["checkpoint_restored"]
    assert project.graph.get_solution()["planned_nodes"] == solved["planned_nodes"]


def test_worker_status_does_not_wait_for_running_operation(source_project, monkeypatch):
    _, api, runtime, old = source_project
    project = new_remote(api, old)
    assert project.restore()["valid"]
    project.activate()
    with monkeypatch.context() as patch:
        patch.setattr(runtime, "project_lock", SimpleNamespace(locked=lambda: True))
        status = project.status()
    assert status["operation_running"]
    assert status["operations"]["graph.solve"]["requires"][0]["code"] == "project_busy"


def test_restoration_can_repeat_across_multiple_new_project_ids(source_project):
    store, api, _, old = source_project
    for _ in range(2):
        project = new_remote(api, old)
        report = project.restore()
        assert report["valid"] and report["restored"]["planning"], report
        assert project.activate()["checkpoint_restored"]
        assert project.graph.solve()["reused"]
        before = (project.path / "result.json").read_bytes()
        assert project.graph.save_result()["valid"]
        assert (project.path / "result.json").read_bytes() == before
        copied = project.graph.save_result(project.path / "copy-result.json")
        assert Path(copied["local_path"]).read_bytes() == before
        placements = project.export_placements()
        placement_bytes = (project.path / placements["file"]).read_bytes()
        assert project.save_placements()["valid"]
        assert (project.path / placements["file"]).read_bytes() == placement_bytes
        project.close()
        remove_server_copy(store, project)
        old = project


def test_status_and_real_guards_agree_about_incomplete_metrics(runtime_session, tmp_path):
    _, api, _ = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "status")
    project.activate()
    status = project.status()
    assert status["operations"]["graph.compute_metrics"]["requires"][0]["code"] == "candidate_graph_missing"
    assert project.graph.compute_metrics(edge_metrics=[])["issues"][0]["code"] == "candidate_graph_missing"
    candidates = project.graph.build_candidate_edges()
    project.graph.compute_metrics(edge_metrics=costs(candidates)[:1])
    status = project.status()
    assert status["operations"]["graph.solve"]["requires"][0]["code"] == "metrics_incomplete"
    assert project.graph.solve()["issues"][0]["code"] == "metrics_incomplete"
