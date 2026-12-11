"""Durable raw-feature chunks and their index; all cache semantics stay server-side.

Persist only appended records at a finished operation/batch boundary. The journal
commits the index publication and recovery pointer together. Old chunks remain
immutable dependencies; no delta is ever written over a full features.json.
Restore validates each published file before making a cache visible to runtime.
"""
from cisei_lib.project_io.activation_timing import activation_stage, timed_activation
from itertools import islice
import re

from app.feature_cache import FeatureCache
from cisei_lib.project_io.output_files import write_json_output, read_published_json

INDEX = "outputs/features/index.json"
CHUNK_ENTRIES = 256


def _previous(outputs):
    publication = outputs.checkpoint_manifest("features")
    if publication is None:
        return None, []
    inventory = publication["outputs"]
    descriptors = [item for item in inventory["files"] + inventory.get("requires", [])
                   if item["role"] in {"feature_cache", "feature_cache_index"}]
    index = next((item for item in descriptors if item["role"] == "feature_cache_index"), None)
    if index is None:
        raise ValueError("Feature checkpoint has no index")
    return read_published_json(outputs, index), descriptors


def prepare_feature_artifacts(outputs, cache):
    """Write changed chunks/index; return new files and exact prior dependencies.

    Caller publishes these together with any planning checkpoint and commits
    the features pointer in that same operation transaction.
    """
    if cache is None:
        return [], []
    previous, descriptors = _previous(outputs)
    with cache._lock:
        generation, total = cache.generation, len(cache.records)
        reusable = previous is not None and previous["generation"] == generation and previous["entry_count"] <= total
        start = previous["entry_count"] if reusable else 0
        if reusable and start == total:
            return [], descriptors
        chunks = list(previous["chunks"]) if reusable else []
        dependencies = [item for item in descriptors if item["role"] == "feature_cache"] if reusable else []
        files = []
        entries = islice(cache.records.values(), start, total)
        while batch := list(islice(entries, CHUNK_ENTRIES)):
            stop = start + len(batch)
            name = f"outputs/features/{generation}/{start}-{stop}.json"
            write_json_output(outputs.destination(name), {
                "format": "cisei-feature-cache", "version": 1, "generation": generation,
                "start": start, "stop": stop, "entries": batch})
            chunks.append({"path": name, "start": start, "stop": stop})
            files.append((name, "feature_cache", "application/json"))
            start = stop
        write_json_output(outputs.destination(INDEX), {
            "format": "cisei-feature-cache-index", "version": 1, "generation": generation,
            "cursor": f"{generation}:{total}", "entry_count": total, "chunks": chunks})
    files.append((INDEX, "feature_cache_index", "application/json"))
    return files, dependencies


@timed_activation("Restore Features cache")
def restore_features(outputs):
    """Return a fully verified cache, or None when no checkpoint was published."""
    index, descriptors = _previous(outputs)
    if index is None:
        return None
    generation = index["generation"]
    if (index.get("format") != "cisei-feature-cache-index"
            or type(index.get("version")) is not int or index["version"] != 1
            or not isinstance(generation, str) or not re.fullmatch(r"[0-9a-f]{32}", generation)
            or type(index["entry_count"]) is not int or index["entry_count"] < 0
            or index["cursor"] != f"{generation}:{index['entry_count']}"
            or not isinstance(index.get("chunks"), list)):
        raise ValueError("Invalid feature checkpoint index")
    versions = {item["path"]: item for item in descriptors if item["role"] == "feature_cache"}
    cache, expected = FeatureCache(), 0
    for chunk in index["chunks"]:
        if (not isinstance(chunk, dict) or type(chunk.get("start")) is not int
                or type(chunk.get("stop")) is not int
                or chunk["start"] != expected or chunk["stop"] <= expected):
            raise ValueError("Feature checkpoint has a gap or overlapping chunks")
        document = read_published_json(outputs, versions[chunk["path"]])
        if document.get("generation") != generation or document.get("start") != expected or document.get("stop") != chunk["stop"]:
            raise ValueError("Feature chunk identity mismatch")
        with activation_stage('Validate and index feature records'):
            partial = FeatureCache.from_document(document)
        if len(partial.records) != chunk["stop"] - expected or cache.records.keys() & partial.records.keys():
            raise ValueError("Duplicate or missing feature records")
        cache.records.update(partial.records)
        expected = chunk["stop"]
    if expected != index["entry_count"] or len(versions) != len(index["chunks"]):
        raise ValueError("Feature checkpoint is incomplete")
    cache.generation = generation
    return cache
