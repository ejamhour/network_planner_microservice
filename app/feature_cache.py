"""Portable raw-feature cache, independent of metric formulas and planner state."""
from copy import deepcopy
import json
from itertools import islice
from math import isfinite
from threading import Lock
from uuid import uuid4

from cisei_lib.io.async_geo_service_pool import AsyncGeoServicePool, FeatureRequest


class FeatureCache:
    def __init__(self):
        self.records = {}
        self.generation = uuid4().hex
        self._lock = Lock()

    @property
    def revision(self):
        return f"{self.generation}:{len(self.records)}"

    @staticmethod
    def key(source, request):
        return (source.rstrip("/"), AsyncGeoServicePool._make_key(request))

    def export(self):
        return self.export_since()[0]

    def export_since(self, *, cursor=None, if_revision=None):
        with self._lock:
            revision = self.revision
            generation, _, offset = (cursor or "").partition(":")
            start = 0
            partial = False
            if generation == self.generation and offset.isascii() and offset.isdecimal() and len(offset) <= 20:
                start = int(offset)
                partial = start <= len(self.records)
            if if_revision == revision or (partial and cursor == revision):
                return None, revision, False
            entries = list(islice(self.records.values(), start if partial else 0, None))
        return {"format": "cisei-feature-cache", "version": 1,
                "entries": deepcopy(entries)}, revision, partial

    @classmethod
    def from_document(cls, document):
        if document.get("format") != "cisei-feature-cache" or document.get("version") != 1:
            raise ValueError("Unsupported feature cache format/version")
        if not isinstance(document.get("entries"), list):
            raise ValueError("Feature cache requires an entries list")
        cache = cls()
        for entry in document["entries"]:
            source = entry["source"]
            if not isinstance(source, str) or not source:
                raise ValueError("Feature source must be a nonempty service URL")
            values = entry["request"]
            for field in ("tx", "rx"):
                if len(values[field]) != 2:
                    raise ValueError(f"{field} requires latitude and longitude")
            numbers = [*values["tx"], *values["rx"], values["tx_ha"], values["rx_ha"], values["freq_mhz"]]
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v) for v in numbers):
                raise ValueError("Feature coordinates, heights and frequency must be finite numbers")
            if values["freq_mhz"] <= 0:
                raise ValueError("Feature frequency must be positive")
            if not isinstance(values.get("options", {}), dict) or not isinstance(entry["features"], dict):
                raise ValueError("Feature options and features must be objects")
            json.dumps(entry, allow_nan=False)
            request = FeatureRequest(**values)
            key = cls.key(source, request)
            if key in cache.records:
                raise ValueError("Duplicate feature cache key")
            cache.records[key] = deepcopy(entry)
        return cache


class CachedGeo:
    """Start the external pool only when the project's raw cache misses."""
    def __init__(self, runtime, cache, *, cache_name=None, feature_group="full", **pool_options):
        self.runtime, self.cache, self.pool_options = runtime, cache, pool_options
        self.pool = None
        if feature_group not in {"full", "terrain_propagation"}:
            raise ValueError("Unsupported feature group")
        self.feature_group = feature_group
        self.cache_name = cache_name if cache_name != "default" else None
        if self.cache_name is None and feature_group != "full":
            self.cache_name = feature_group

    async def get_features(self, tx, rx, *, tx_ha, rx_ha, freq_mhz, **options):
        if self.feature_group != "full":
            options = {**options, "_feature_group": self.feature_group}
        if self.cache_name is not None:
            options = {**options, "_cache_name": self.cache_name}
        request = FeatureRequest(tuple(tx), tuple(rx), tx_ha, rx_ha, freq_mhz, options)
        source = self.pool_options["base_url"].rstrip("/")
        key = self.cache.key(source, request)
        if key not in self.cache.records:
            if self.pool is None:
                self.pool = await self.runtime.get_geo_pool(**self.pool_options)
            features = await self.pool.get_features(tx, rx, tx_ha=tx_ha, rx_ha=rx_ha,
                                                    freq_mhz=freq_mhz, **options)
            entry = {"source": source, "request": {
                "tx": list(tx), "rx": list(rx), "tx_ha": tx_ha, "rx_ha": rx_ha,
                "freq_mhz": freq_mhz, "options": deepcopy(options)}, "features": deepcopy(features)}
            # Never persist a cache artifact that cannot be imported later.
            FeatureCache.from_document({"format": "cisei-feature-cache", "version": 1, "entries": [entry]})
            with self.cache._lock:
                self.cache.records.setdefault(key, entry)
        return deepcopy(self.cache.records[key]["features"])

    async def point_samples(self, points, **options):
        """Terrain samples used by infrastructure search; raw link cache is unchanged."""
        if self.pool is None:
            self.pool = await self.runtime.get_geo_pool(**self.pool_options)
        return await self.pool.point_samples(points, **options)
