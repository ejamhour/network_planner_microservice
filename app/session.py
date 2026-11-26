from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

from cisei_lib.io.async_geo_service_pool import AsyncGeoServicePool


class UserRuntime:
    """
    Per-worker planning runtime.

    The hub creates one worker process per user/session. This object stores the
    in-memory planning state owned by that worker: one active saved project, the
    latest planner execution results, and reusable feature-service client pools.

    The pools do not create local RF/GDAL state. They keep HTTP workers and an
    edge-feature cache alive while this planning worker lives, so repeated
    planning runs can avoid recalculating features for unchanged links.
    Legacy scenario dictionaries remain for compatibility; SDK v2 activation
    owns the active-project slot and closes its pools before allowing a switch.
    """

    def __init__(self):
        self.session_id = uuid4().hex
        self._next_pool_number = 0
        self._pool_lock = asyncio.Lock()
        self.planning_scenarios = {}
        self.project_equipment = None
        self.project_lock = asyncio.Lock()
        self.active_project = None
        self.candidate_options = {}
        self.planning_runs = {}
        self.active_project_source = None
        self.active_compiled_hash = None
        self.project_cleanup_pending = False
        self.planning_planners = {}
        self.mesh_planners = {}
        self.cell_planners = {}
        self.mesh_progress = {}
        self.feature_caches = {}
        self.geo_pools: dict[tuple[Any, ...], AsyncGeoServicePool] = {}

    async def get_geo_pool(
        self,
        *,
        base_url: str,
        user_prefix: str,
        pool_size: int,
        timeout: float,
    ) -> AsyncGeoServicePool:
        """
        Return a started reusable geo-service pool for these connection params.

        A different key creates a different pool because the feature-service
        workers and local cache are tied to base URL, user prefix, pool size and
        request timeout.
        """
        key = (base_url, user_prefix, pool_size, float(timeout))
        # Serialize creation so simultaneous requests reuse one registered pool.
        async with self._pool_lock:
            pool = self.geo_pools.get(key)
            if pool is None:
                pool_number = self._next_pool_number
                self._next_pool_number += 1
                pool = AsyncGeoServicePool(
                    base_url=base_url,
                    user_prefix=user_prefix,
                    pool_size=pool_size,
                    timeout=timeout,
                    session_id=self.session_id,
                    pool_number=pool_number,
                )
                # Retain ownership even if startup cleanup fails.
                self.geo_pools[key] = pool
            try:
                await pool.start()
            except Exception:
                if not pool.worker_ids and not pool.cleanup_errors:
                    del self.geo_pools[key]
                raise
            return pool

    async def cancel_mesh_jobs(self) -> None:
        """Record orderly interruption before closing owned feature resources."""
        import asyncio
        tasks = [state.get("task") for state in self.mesh_progress.values()]
        tasks = [task for task in tasks if task is not None and not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def close_geo_pools(self) -> None:
        """Close owned pools; retain failed cleanup for inspection and retry."""
        errors = []
        async with self._pool_lock:
            for key, pool in list(self.geo_pools.items()):
                try:
                    await pool.close()
                except Exception as exc:
                    errors.append(str(exc))
                else:
                    del self.geo_pools[key]
        if errors:
            raise RuntimeError(
                "Failed to close one or more geo pools: " + "; ".join(errors)
            )

    def geo_pool_status(self) -> list[dict[str, Any]]:
        """Return cache/status metadata for active geo-service pools."""
        rows = []
        for (base_url, user_prefix, pool_size, timeout), pool in self.geo_pools.items():
            rows.append(
                {
                    "base_url": base_url,
                    "user_prefix": user_prefix,
                    "session_id": pool.session_id,
                    "pool_number": pool.pool_number,
                    "worker_ids": pool.worker_ids,
                    "cleanup_errors": list(pool.cleanup_errors),
                    "pool_size": pool_size,
                    "timeout": timeout,
                    "cache_size": pool.cache_size(),
                    "in_flight": pool.in_flight_count(),
                }
            )
        return rows
