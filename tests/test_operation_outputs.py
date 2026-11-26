"""Output transport failures must be recoverable without re-running planning."""
import json
import sqlite3
from types import SimpleNamespace
from uuid import uuid4

import pytest
import requests
from fastapi.testclient import TestClient

from app import main_hub as hub
from app.routes_projects import get_project_store
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.project_store import ProjectStore
from cisei_planning_sdk_v2.output_delivery import OutputDelivery, OutputDeliveryError


@pytest.fixture
def transport(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path / "server")
    identity = store.create("projects/test")
    monkeypatch.setitem(hub.hub_app.dependency_overrides, get_project_store, lambda: store)
    with TestClient(hub.hub_app) as api:
        yield store, identity, api


def publish(store, identity, contents, *, operation_id=None):
    service = OperationOutputs(store, identity)
    for name, content in contents.items():
        path = service.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return service.publish(operation_id or uuid4().hex, {"method": "test"}, {"valid": True},
        [(name, "checkpoint", "application/octet-stream") for name in contents],
        input_revision=1, input_hash="a" * 64)


class Transport:
    def __init__(self, api):
        self.api, self.calls, self.corrupt = api, [], set()

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        kwargs.pop("timeout", None)
        kwargs.pop("stream", None)
        result = self.api.request(method, url, follow_redirects=kwargs.pop("allow_redirects", False), **kwargs)
        response = requests.Response()
        response.status_code, response.url = result.status_code, str(result.url)
        response._content = result.content + (b"broken" if url in self.corrupt else b"")
        response._content_consumed = True
        response.headers = dict(result.headers)
        return response


def receiver(tmp_path, identity, api):
    local = tmp_path / "local"
    local.mkdir()
    client = SimpleNamespace(base_url="http://testserver", timeout=10, session=Transport(api))
    def request(method, path, **kwargs):
        response = client.session.request(method, client.base_url + path, **kwargs)
        response.raise_for_status()
        return response.json()
    client._request = request
    project = SimpleNamespace(path=local, project_id=identity["project_id"], server_url=client.base_url,
                              _recovery_token=identity["recovery_token"], _client=client)
    return OutputDelivery(project)


def completed(delivery, operation_id):
    with delivery._journal() as journal:
        return journal.execute("SELECT complete FROM operations WHERE id=?", (operation_id,)).fetchone()[0]


def test_immutable_authorized_download_and_recovery(transport):
    store, identity, api = transport
    response = publish(store, identity, {"outputs/result.bin": b"old"})
    descriptor = response["outputs"]["files"][0]
    publish(store, identity, {"outputs/result.bin": b"new"})
    headers = {"X-Project-Token": identity["recovery_token"]}
    assert api.get(descriptor["download_path"]).status_code == 422
    assert api.get(descriptor["download_path"], headers={"X-Project-Token": "wrong"}).status_code == 403
    assert api.get(descriptor["download_path"], headers=headers).content == b"old"
    recovered = api.get(descriptor["download_path"].split("/files/")[0], headers=headers).json()
    assert recovered["data"] == {"state": "completed", "report": {"valid": True}}
    assert recovered["outputs"] == response["outputs"]
    assert str(store.root) not in json.dumps(recovered)
    assert api.get(descriptor["download_path"].replace("result.bin", "secret"), headers=headers).status_code == 404
    OperationOutputs(store, identity).download(response["outputs"]["operation_id"], "outputs/result.bin")[0].unlink()
    assert api.get(descriptor["download_path"], headers=headers).status_code == 410


def test_publication_replay_conflict_and_failed_snapshot(transport):
    store, identity, _ = transport
    response = publish(store, identity, {"result.json": b"one"})
    service = OperationOutputs(store, identity)
    op = response["outputs"]["operation_id"]
    assert service.publish(op, {"method": "test"}, {}, [], input_revision=1, input_hash="a"*64) == response
    with pytest.raises(ValueError, match="conflict"):
        service.publish(op, {}, {}, [], input_revision=1, input_hash="a"*64)
    missing = uuid4().hex
    with pytest.raises(ValueError):
        service.publish(missing, {}, {}, [("missing", "checkpoint", None)], input_revision=1, input_hash=None)
    with pytest.raises(KeyError):
        service.recover(missing)


def test_download_skip_changed_file_and_issuing_project(transport, tmp_path):
    store, identity, api = transport
    envelope = publish(store, identity, {"outputs/cache.bin": b"x" * (2 * 1024 * 1024 + 13)})
    delivery = receiver(tmp_path, identity, api)
    delivery.project._client.project = SimpleNamespace(path=tmp_path / "wrong")
    assert delivery.receive(envelope) == {"valid": True}
    path = delivery.project.path / "outputs/cache.bin"
    assert path.stat().st_size == 2 * 1024 * 1024 + 13
    assert completed(delivery, envelope["outputs"]["operation_id"]) == 1
    assert len(delivery.project._client.session.calls) == 1
    delivery.receive(envelope)
    assert len(delivery.project._client.session.calls) == 1
    path.write_bytes(b"edited")
    delivery.receive(envelope)
    assert len(delivery.project._client.session.calls) == 2
    assert not (tmp_path / "wrong").exists()


def test_partial_save_hash_failure_recovery_does_not_plan(transport, tmp_path):
    store, identity, api = transport
    envelope = publish(store, identity, {"outputs/a": b"first", "outputs/b": b"second"})
    delivery = receiver(tmp_path, identity, api)
    op = envelope["outputs"]["operation_id"]
    session = delivery.project._client.session
    bad_url = delivery.project.server_url + envelope["outputs"]["files"][1]["download_path"]
    session.corrupt.add(bad_url)
    with pytest.raises(OutputDeliveryError) as caught:
        delivery.receive(envelope)
    assert caught.value.operation_id == op
    assert caught.value.report == {"valid": True}
    assert completed(delivery, op) == 0
    assert (delivery.project.path / "outputs/a").read_bytes() == b"first"
    assert not (delivery.project.path / "outputs/b").exists()
    session.corrupt.clear()
    assert delivery.recover(op) == {"valid": True}
    assert completed(delivery, op) == 1
    assert all(method == "get" for method, _, _ in session.calls)
    assert (delivery.project.path / "outputs/b").read_bytes() == b"second"


def test_disk_failure_preserves_previous_file_and_pending(transport, tmp_path, monkeypatch):
    store, identity, api = transport
    delivery = receiver(tmp_path, identity, api)
    old = publish(store, identity, {"result.json": b"previous"})
    delivery.receive(old)
    new = publish(store, identity, {"result.json": b"replacement"})
    def fail(*args):
        raise OSError("disk full")
    monkeypatch.setattr("cisei_planning_sdk_v2.output_delivery.os.replace", fail)
    with pytest.raises(OutputDeliveryError):
        delivery.receive(new)
    assert (delivery.project.path / "result.json").read_bytes() == b"previous"
    assert completed(delivery, new["outputs"]["operation_id"]) == 0
    assert sorted(path.name for path in delivery.project.path.iterdir()) == [".outputs", "result.json"]


def test_existing_evaluation_conflict_identifies_file_and_allows_recovery(transport, tmp_path):
    store, identity, api = transport
    delivery = receiver(tmp_path, identity, api)
    target = delivery.project.path / "evaluation.json"
    target.write_bytes(b"notebook evaluation")
    envelope = publish(store, identity, {"evaluation.json": b"server evaluation"})
    operation_id = envelope["outputs"]["operation_id"]
    with pytest.raises(OutputDeliveryError) as caught:
        delivery.receive(envelope)
    assert caught.value.conflicting_path == "evaluation.json"
    assert caught.value.operation_id == operation_id
    assert target.read_bytes() == b"notebook evaluation"
    assert completed(delivery, operation_id) == 0
    backup = target.with_name("evaluation.previous.json")
    target.rename(backup)
    delivery.recover(operation_id)
    assert completed(delivery, operation_id) == 1
    assert target.read_bytes() == b"server evaluation"
    assert backup.read_bytes() == b"notebook evaluation"


@pytest.mark.parametrize("name", ["../escape", "/absolute", "C:/drive", "a\\b", "a//b", "a/./b", "NUL.txt", "a.", ".session.json", "scenario.toml", ".git/config", ".outputs/private"])
def test_unsafe_paths_rejected_before_download(transport, tmp_path, name):
    store, identity, api = transport
    envelope = publish(store, identity, {"result.json": b"x"})
    envelope["outputs"]["files"][0]["path"] = name
    delivery = receiver(tmp_path, identity, api)
    with pytest.raises(OutputDeliveryError):
        delivery.receive(envelope)
    assert not delivery.project._client.session.calls


def test_input_and_older_sequence_protection(transport, tmp_path):
    store, identity, api = transport
    delivery = receiver(tmp_path, identity, api)
    old = publish(store, identity, {"outputs/a": b"old"})
    new = publish(store, identity, {"outputs/a": b"new"})
    delivery.receive(new)
    with pytest.raises(OutputDeliveryError):
        delivery.receive(old)
    assert (delivery.project.path / "outputs/a").read_bytes() == b"new"
    delivery.remember_inputs(["outputs/a"])
    third = publish(store, identity, {"outputs/a": b"third"})
    with pytest.raises(OutputDeliveryError):
        delivery.receive(third)
    assert (delivery.project.path / "outputs/a").read_bytes() == b"new"


def test_pending_identity_saved_before_dispatch(transport, tmp_path):
    _, identity, api = transport
    delivery = receiver(tmp_path, identity, api)
    def dispatch(method, path, **kwargs):
        op = kwargs["headers"]["X-Operation-ID"]
        assert completed(delivery, op) == 0
        return {"status": "OK", "data": {"valid": True}}
    delivery.project._client._request = dispatch
    with pytest.raises(OutputDeliveryError, match="omitted"):
        delivery.request("post", "test", artifact_operation=True, json={"value": 1})


def test_lost_response_keeps_recoverable_operation_id(transport, tmp_path):
    store, identity, api = transport
    delivery = receiver(tmp_path, identity, api)
    actual_request = delivery.project._client._request
    def lost_response(method, path, **kwargs):
        publish(store, identity, {"result.json": b"done"}, operation_id=kwargs["headers"]["X-Operation-ID"])
        raise requests.ConnectionError("response lost")
    delivery.project._client._request = lost_response
    with pytest.raises(OutputDeliveryError) as caught:
        delivery.request("post", "fake-producer", artifact_operation=True)
    op = caught.value.operation_id
    assert completed(delivery, op) == 0
    delivery.project._client._request = actual_request
    assert delivery.recover(op) == {"valid": True}
    assert (delivery.project.path / "result.json").read_bytes() == b"done"


def test_prior_dependency_and_expected_failure_report(transport, tmp_path):
    store, identity, api = transport
    prior = publish(store, identity, {"outputs/dependency": b"reusable"})
    current = OperationOutputs(store, identity).publish(uuid4().hex, {},
        {"valid": False, "issues": ["planning failed"]}, [], input_revision=1,
        input_hash="a" * 64, requires=prior["outputs"]["files"])
    delivery = receiver(tmp_path, identity, api)
    assert delivery.receive(current) == current["data"]
    assert (delivery.project.path / "outputs/dependency").read_bytes() == b"reusable"


@pytest.mark.parametrize("mutation", ["hash", "size", "project", "version", "url", "collision"])
def test_invalid_inventory_and_same_size_corruption(transport, tmp_path, mutation):
    store, identity, api = transport
    envelope = publish(store, identity, {"outputs/item": b"actual"})
    delivery = receiver(tmp_path, identity, api)
    item = envelope["outputs"]["files"][0]
    if mutation == "hash":
        item["sha256"] = "0" * 64
    elif mutation == "size":
        item["size"] += 1
    elif mutation == "project":
        envelope["outputs"]["project_id"] = uuid4().hex
    elif mutation == "version":
        envelope["outputs"]["version"] = 99
    elif mutation == "url":
        item["download_path"] = "https://evil.invalid/collect-token"
    else:
        envelope["outputs"]["files"].append({**item, "path": "OUTPUTS/item"})
    with pytest.raises(OutputDeliveryError):
        delivery.receive(envelope)
    assert not (delivery.project.path / "outputs/item").exists()


def test_source_publication_and_local_symlink_rejected(transport, tmp_path):
    store, identity, api = transport
    service = OperationOutputs(store, identity)
    (service.folder / "nodes.csv").write_text("source")
    with sqlite3.connect(service.directory / ".sync.sqlite") as database:
        database.execute("CREATE TABLE inputs (path TEXT)")
        database.execute("INSERT INTO inputs VALUES ('projects/test/nodes.csv')")
    with pytest.raises(ValueError, match="source"):
        service.publish(uuid4().hex, {}, {}, [("nodes.csv", "checkpoint", None)], input_revision=1, input_hash=None)
    envelope = publish(store, identity, {"outputs/file": b"data"})
    delivery = receiver(tmp_path, identity, api)
    outside = tmp_path / "outside"
    outside.mkdir()
    (delivery.project.path / "outputs").symlink_to(outside, target_is_directory=True)
    with pytest.raises(OutputDeliveryError):
        delivery.receive(envelope)
    assert not list(outside.iterdir())


def test_pending_save_failure_prevents_dispatch(transport, tmp_path, monkeypatch):
    _, identity, api = transport
    delivery = receiver(tmp_path, identity, api)
    calls = []
    delivery.project._client._request = lambda *a, **kw: calls.append(a)
    def fail(*args):
        raise OSError("read-only disk")
    monkeypatch.setattr(delivery, "prepare", fail)
    with pytest.raises(OSError):
        delivery.request("post", "test", artifact_operation=True)
    assert not calls
