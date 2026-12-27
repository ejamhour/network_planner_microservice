"""Incremental raw-cache delivery, restart reuse and partial failure boundaries."""
import json
import sqlite3
from pathlib import Path
from uuid import uuid4

import pytest
import tomlkit

from app.feature_cache import FeatureCache
from app.project_runtime import feature_artifacts
from app.project_runtime.feature_artifacts import prepare_feature_artifacts, restore_features, INDEX
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_planning_sdk_v2 import OutputDeliveryError
from test_operation_outputs import transport, receiver
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session, graph_project, worker_disconnect


def cache_entries(count, start=0):
    return [{"source": "http://features.test", "request": {
        "tx": [1, 2], "rx": [3, i], "tx_ha": 10, "rx_ha": 5, "freq_mhz": 900,
        "options": {}}, "features": {"dist_m": i + 1}}
        for i in range(start, start + count)]


def publish(outputs, cache):
    files, dependencies = prepare_feature_artifacts(outputs, cache)
    return outputs.publish(uuid4().hex, {}, {"valid": True}, files,
        input_revision=1, input_hash="a" * 64, requires=dependencies, checkpoint_keys=("features",))


def test_chunks_append_no_change_dependencies_and_generation_reset(transport, tmp_path, monkeypatch):
    store, identity, api = transport
    outputs = OperationOutputs(store, identity)
    monkeypatch.setattr(feature_artifacts, "CHUNK_ENTRIES", 2)
    cache = FeatureCache.from_document({"format": "cisei-feature-cache", "version": 1, "entries": cache_entries(3)})
    delivery = receiver(tmp_path, identity, api)
    first = publish(outputs, cache)
    delivery.receive(first)
    assert len(first["outputs"]["files"]) == 3  # Two chunks and the index.
    old_chunk = first["outputs"]["files"][0]
    assert restore_features(outputs).records == cache.records
    more = FeatureCache.from_document({"format": "cisei-feature-cache", "version": 1, "entries": cache_entries(2, 3)})
    cache.records.update(more.records)
    second = publish(outputs, cache)
    delivery.receive(second)
    assert len(second["outputs"]["files"]) == 2
    assert len(second["outputs"]["requires"]) == 2
    assert restore_features(outputs).records == cache.records
    calls = len(delivery.project._client.session.calls)
    third = publish(outputs, cache)
    assert third["outputs"]["files"] == []
    delivery.receive(third)
    assert len(delivery.project._client.session.calls) == calls
    missing = delivery.project.path / old_chunk["path"]
    missing.unlink()
    delivery.receive(third)
    assert missing.exists() and len(delivery.project._client.session.calls) == calls + 1
    replacement = FeatureCache.from_document(cache.export())
    reset = publish(outputs, replacement)
    assert reset["outputs"]["requires"] == []
    delivery.receive(reset)
    assert json.loads((delivery.project.path / INDEX).read_bytes())["generation"] == replacement.generation
    assert restore_features(outputs).generation == replacement.generation


def test_failed_publication_preserves_last_restore_point(transport, monkeypatch):
    store, identity, _ = transport
    outputs = OperationOutputs(store, identity)
    cache = FeatureCache.from_document({"format": "cisei-feature-cache", "version": 1, "entries": cache_entries(1)})
    original = publish(outputs, cache)
    cache.records.update(FeatureCache.from_document({"format": "cisei-feature-cache", "version": 1, "entries": cache_entries(1, 1)}).records)
    def fail(*args, **kwargs):
        raise OSError("snapshot storage failure")
    monkeypatch.setattr(outputs, "publish", fail)
    with pytest.raises(OSError):
        publish(outputs, cache)
    assert outputs.checkpoint("features") == original
    assert len(restore_features(outputs).records) == 1


def test_checkpoint_pointer_and_publication_commit_atomically(transport):
    store, identity, _ = transport
    outputs = OperationOutputs(store, identity)
    cache = FeatureCache.from_document({"format": "cisei-feature-cache", "version": 1, "entries": cache_entries(1)})
    first = publish(outputs, cache)
    cache.records.update(FeatureCache.from_document({"format": "cisei-feature-cache", "version": 1, "entries": cache_entries(1, 1)}).records)
    connection = outputs._connection()
    try:
        connection.execute("CREATE TRIGGER fail_checkpoint BEFORE INSERT ON checkpoints BEGIN SELECT RAISE(ABORT, 'checkpoint commit failure'); END")
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(sqlite3.IntegrityError):
        publish(outputs, cache)
    assert outputs.checkpoint("features") == first
    assert len(restore_features(outputs).records) == 1


def test_empty_cache_has_a_valid_index_and_no_change_export(transport):
    store, identity, _ = transport
    outputs, cache = OperationOutputs(store, identity), FeatureCache()
    first = publish(outputs, cache)
    assert len(first["outputs"]["files"]) == 1
    restored = restore_features(outputs)
    assert restored.revision == cache.revision and not restored.records
    assert publish(outputs, cache)["outputs"]["files"] == []


def test_failed_local_save_keeps_pending_receipt_and_recovers(transport, tmp_path, monkeypatch):
    store, identity, api = transport
    outputs = OperationOutputs(store, identity)
    cache = FeatureCache.from_document({"format": "cisei-feature-cache", "version": 1, "entries": cache_entries(2)})
    envelope = publish(outputs, cache)
    delivery = receiver(tmp_path, identity, api)
    from cisei_planning_sdk_v2 import output_delivery
    replace = output_delivery.os.replace
    def fail(source, destination):
        if Path(destination).name == "index.json":
            raise OSError("client disk failure")
        return replace(source, destination)
    with monkeypatch.context() as patch:
        patch.setattr(output_delivery.os, "replace", fail)
        with pytest.raises(OutputDeliveryError):
            delivery.receive(envelope)
    with delivery._journal() as journal:
        assert journal.execute("SELECT complete FROM operations").fetchone() == (0,)
    assert delivery.recover(envelope["outputs"]["operation_id"])["valid"]
    assert json.loads((delivery.project.path / INDEX).read_bytes())["entry_count"] == 2


@pytest.fixture
def featured_project(runtime_session, tmp_path):
    store, api, runtime = runtime_session
    project = graph_project(sdk_for(tmp_path / "client", api), "graph")
    document = tomlkit.parse(project.scenario_path.read_text())
    document["metrics"] = {"wisun": {"spec": 'version=1\nresult="metric"\n[expressions]\nmetric="features.dist_m"'}}
    project.scenario_path.write_text(tomlkit.dumps(document))
    project.sync()
    assert project.build()["valid"] and project.activate()["valid"]
    project.graph.build_candidate_edges()
    return store, api, runtime, project


def test_batches_restore_after_worker_state_loss_without_geo(featured_project):
    store, _, runtime, project = featured_project
    fetched = []
    class Geo:
        async def get_features(self, *args, **kwargs):
            fetched.append(args)
            return {"dist_m": 1.0}
    async def pool(**kwargs):
        return Geo()
    runtime.get_geo_pool = pool
    offset = 0
    while True:
        report = project.graph.compute_metrics(geo_base_url="http://features.test", batch_size=2, batch_offset=offset)
        assert report["valid"]
        if report["complete"]:
            break
        offset = report["batch"]["next_offset"]
    assert fetched
    local = json.loads((project.path / INDEX).read_bytes())
    assert local["entry_count"] == len(runtime.feature_caches[project.project_id].records)
    worker_disconnect(runtime)  # Timeout preserves the published cache on disk.
    assert not runtime.feature_caches
    async def forbidden(**kwargs):
        pytest.fail("Persisted cache must avoid external feature extraction")
    runtime.get_geo_pool = forbidden
    assert project.activate()["valid"]
    assert runtime.feature_caches[project.project_id].revision == local["cursor"]
    project.graph.build_candidate_edges()
    assert project.graph.compute_metrics(geo_base_url="http://features.test")["valid"]


def test_partial_feature_failure_is_delivered_before_invalid_report(featured_project, monkeypatch):
    _, _, runtime, project = featured_project
    from app.project_runtime import execution_routes
    from app.feature_cache import CachedGeo
    class Geo:
        async def get_features(self, *args, **kwargs):
            return {"dist_m": 1.0}
    async def pool(**kwargs):
        return Geo()
    runtime.get_geo_pool = pool
    calls = []
    async def failed(runtime, project_id, body):
        calls.append(1)
        cache = runtime.feature_caches.setdefault(project_id, FeatureCache())
        geo = CachedGeo(runtime, cache, base_url="http://features.test")
        await geo.get_features((1, 2), (3, 4), tx_ha=10, rx_ha=5, freq_mhz=900)
        raise ValueError("Controlled failure after fetching a reusable record")
    monkeypatch.setattr(execution_routes, "compute_execution_metrics", failed)
    report = project.graph.compute_metrics()
    assert not report["valid"]
    assert json.loads((project.path / INDEX).read_bytes())["entry_count"] == 1
    with project._outputs._journal() as journal:
        rows = journal.execute("SELECT id,response,complete FROM operations WHERE project=?", (project.project_id,)).fetchall()
    operation_id = next(op for op, response, complete in rows if response and json.loads(response).get("data", {}).get("stage") == "graph_metrics")
    assert not project.recover_operation(operation_id)["valid"]
    assert calls == [1]


def test_corrupt_checkpoint_blocks_activation_without_publishing_runtime(featured_project):
    store, _, runtime, project = featured_project
    cache = FeatureCache.from_document({"format": "cisei-feature-cache", "version": 1, "entries": cache_entries(1)})
    outputs = OperationOutputs(store, {"project_id": project.project_id, "project_path": project.project_path})
    envelope = publish(outputs, cache)
    descriptor = envelope["outputs"]["files"][0]
    outputs.download(envelope["outputs"]["operation_id"], descriptor["path"])[0].write_bytes(b"corrupt")
    worker_disconnect(runtime)
    report = project.activate()
    assert not report["valid"] and report["issues"][0]["code"] == "invalid_feature_checkpoint"
    assert runtime.active_project is None and not runtime.planning_scenarios


def test_separate_feature_and_input_stages(featured_project):
    _, _, runtime, project = featured_project
    calls = []

    class Geo:
        async def get_features(self, *args, **kwargs):
            calls.append(args)
            return {"dist_m": 42.0}

    async def pool(**kwargs):
        return Geo()

    runtime.get_geo_pool = pool
    opts = dict(geo_base_url="http://features.test", bidirectional=True, assume_symmetric_features=True)
    graph = project.graph
    raw = graph.extract_features(**opts)
    assert raw["valid"] and calls
    assert all("tx" not in row for row in raw["records"])
    count = len(calls)
    preview = graph.prepare_metric_inputs(**opts)
    assert preview["valid"] and preview["complete"]
    assert not graph.get_metrics()["valid"]
    planner = runtime.planning_planners[project.project_id]
    assert not planner.edge_metrics
    first = graph.prepare_metric_inputs(batch_size=1, **opts)
    assert first["records"] == preview["records"][:1]
    assert graph.compute_metrics(**opts)["complete"]
    for row in preview["records"]:
        key = row.pop("src"), row.pop("dst")
        assert row == planner.edge_features[key]
        if row.get("kind") != "internal":
            assert row["tx"]["ant_gain"] == row["reverse"]["rx"]["ant_gain"]
            assert planner.edge_metrics[key] == 42.0
    assert len(calls) == count
    assert graph.prepare_metric_inputs(**opts)["valid"]
    assert graph.get_metrics()["valid"]
