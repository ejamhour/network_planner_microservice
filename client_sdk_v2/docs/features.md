# Computing metrics with full or selective Features

Use this guide after the project has been synced, validated, built, activated
and its candidates generated. All RF extraction, raw-cache interpretation and
metric evaluation run on the network/Features services. SDK v2 saves their
generated files locally. The [wire and cache contract](../../project-contracts/feature-extraction.md)
specifies the two implemented extraction paths.

## Choose by metric dependencies

| Choice | When to use it |
| --- | --- |
| `feature_group="full"` | Default; preserve the existing full extraction flow, including environmental descriptors. |
| `feature_group="terrain_propagation"` | Every metric in this run needs only `fspl`, `dist_m`, `delta_diffra`, plus its ordinary radio/antenna inputs. |

The metric formula determines the required features; the caller selects the
group explicitly. The SDK does not infer dependencies or accept an arbitrary
list of features. For a hybrid graph, check all technology metrics. Terrain
is sufficient for the reviewed LTE 450/Wi-SUN link-margin formulas; it is
insufficient for a formula requiring vegetation or building descriptors.
Omitted features are not zeros. Selection does not alter the formula or solve
thresholds, tune antennas, or generate candidates.

```python
# Default full extraction; one call handles all candidates.
metrics = project.cell.compute_metrics(geo_base_url="http://features:8080")

# Alternative selective run; start at offset zero when changing the group.
metrics = project.cell.compute_metrics(
    geo_base_url="http://features:8080",
    feature_group="terrain_propagation",
    batch_offset=0,
)
if metrics["valid"] and metrics["complete"]:
    solution = project.cell.solve(parent_set_size=2)
```

These are alternative runs, not two required stages. Replace `project.cell`
with `project.graph` or `project.mesh` for an already prepared corresponding
planner. Each uses its own endpoint. `geo_base_url` must be reachable from the
network worker: `127.0.0.1` inside that container refers to that container.
When omitted, the server checks `PLANNING_FEATURES_BASE_URL`, then
`FEATURES_SERVICE_URL`, then `GEO_BASE_URL`. An extraction run without an
explicit or configured address fails.

## Core `compute_metrics` arguments

The same keyword arguments are supported on Graph, Cell and Mesh:

| Argument | Default | Meaning |
| --- | --- | --- |
| `feature_group` | `"full"` | Full extraction or `"terrain_propagation"`. |
| `feature_cache_name` | `None` | Optional logical cache version; independent of group selection. |
| `geo_base_url` | `None` | Features hub address as seen by the network worker. |
| `batch_offset` | `0` | First candidate position for this batch. |
| `batch_size` | `None` | Maximum candidate links for one call; omitted means all. |
| `geo_timeout` | `120.0` | Features HTTP timeout in seconds. |
| `geo_pool_size` | `1` | Features client pool size. |
| `geo_user_prefix` | `"planning-api"` | Prefix used when creating pooled Features sessions. |
| `bidirectional` | `None` | Server resolves to true for Mesh, false for Graph/Cell; explicit value overrides it. |
| `assume_symmetric_features` | `None` | Server uses Mesh configuration or false for Graph/Cell. Do not assume directional RF features are symmetric. |
| `edge_metrics` | `None` | Explicit `{src, dst, metric}` candidate costs; bypasses Features and does not populate its raw cache. |

An invalid report has `valid=false` and `issues`; do not proceed to solve.
An incomplete successful report has `complete=false` and requires more batches.
HTTP/authentication/output-delivery errors can raise exceptions instead.

## Batch calls and notebook helpers

The core method processes one batch. Continue with the returned offset:

```python
offset = 0
while True:
    metrics = project.graph.compute_metrics(
        feature_group="terrain_propagation",
        geo_base_url="http://features:8080",
        batch_offset=offset,
        batch_size=20,
    )
    if not metrics["valid"] or metrics["complete"]:
        break
    offset = metrics["batch"]["next_offset"]
```

In notebooks, put this orchestration in the existing helper, keeping cells short:

```python
from cisei_planning_sdk_v2.jupyter import compute_cell_metrics, compute_graph_metrics

metrics = compute_cell_metrics(
    project,
    geo_base_url="http://features:8080",
    feature_group="terrain_propagation",
    batch_size=20,
    geo_timeout=300,
)
```

`compute_graph_metrics` does the same for Graph. Both helpers accept
`geo_base_url=None`, `batch_size=20`, `batch_offset=0`, `geo_timeout=120.0`,
`feature_cache_name=None`, `feature_group="full"` and `on_batch=None`.
`batch_size` must be a positive integer in these helpers. They save each batch
before advancing, stop at the first invalid report, and propagate HTTP/delivery
errors. They perform no local RF calculation or automatic retry. `on_batch`,
when supplied, receives each successful batch report in place of progress text.
Advanced pool/direction options belong to the core method, not these helpers.

For the optional UI, `CellPlanningPanel(project,
feature_group="terrain_propagation", batch_size=20, geo_timeout=300)` exposes
the group under its parameters. Install `client_sdk_v2[jupyter]` and use a
frontend with working ipywidgets support; a printed `VBox(...)` is not a rendered
panel. See the [panel guide](../README.md#lte-simulation-panel).

## Cache versions and incomplete features

A group receives its own cache identity automatically. Choose a new name when
previous values are incomplete or the geographic data/extractor has changed:

```python
metrics = compute_cell_metrics(
    project,
    geo_base_url="http://features:8080",
    feature_group="terrain_propagation",
    feature_cache_name="terrain-data-v2",
    batch_offset=0,
    batch_size=20,
)
```

Names are case-sensitive, 1–64 characters, start with a letter/digit, and contain
only letters, digits, `_`, `-` or `.`. `None`/`"default"` selects that group's
default identity. The full default retains existing raw-cache compatibility;
terrain's default is isolated automatically. The same explicit name cannot mix
full and terrain data. Group/name are networking metadata, not Features body
arguments. All versions share one generated index and chunk layout.

Restart at `batch_offset=0` when changing the group or name; the server rejects
switching on a later batch. Returning to an old name reuses old matching values.
A new metric formula alone does not refresh raw data, and selecting a new name
does not select a different extraction path. Recompute complete costs and solve
after a change. Feature caching has no automatic dataset-version refresh.

## Inspect, reuse and recover

- `project.cell.get_metrics()` inspects current costs without extracting again;
  the Graph/Mesh equivalents behave the same way.
- `show_cell_metrics(metrics)` / `show_graph_metrics(metrics)` attach available
  costs to the matching displayed candidate graph. Link popups expose Metrics;
  these helpers perform no extraction or solve.
- Raw values are saved automatically in `outputs/features/index.json` and its
  chunk files. Costs/candidates are in the planning checkpoint; solved topology
  is in `result.json`. They are separate artifacts.
- On output-delivery failure, recover the pending operation with
  `project.recover_operation(error.operation_id)` before continuing. Recovery
  downloads the accepted files without repeating computation.
- `project.restore()` restores saved generated state into a new synced server
  project. `destination.restore_features_from(source)` transfers only verified
  raw-cache artifacts between studies; it does not copy solved LTE links or
  candidate readiness. See [two-phase studies](../README.md#two-phase-hybrid-study-and-cache-only-transfer).

Unknown groups are rejected. An unavailable terrain endpoint does not fall back
to full extraction: update Features or explicitly choose full. A successful hub
OpenAPI response alone does not prove the worker implements the terrain route.
Check `valid`, `complete` and `issues` in the actual metric response. Always
recover a pending output transfer rather than recomputing to fix a display or
delivery problem.

## Mesh construction costs

`project.mesh.compute_metrics` and `compute_mesh_metrics` automatically reuse
compatible RF costs saved during Mesh construction. The metric inputs and policy
must match; only new/unmatched links evaluate a metric from Features. Each batch
reports `metric_reuse.reused_construction` and `metric_reuse.evaluated`; this does
not claim the latter extracted new geographic data (raw Features may be cached).
Saved/reopened projects retain these costs and summaries. Explicit supplied
`edge_metrics` override automatic reuse. A different known Features endpoint,
non-default cache name, feature group, direction policy or changed radio/antenna/
metric inputs triggers evaluation instead of silently carrying an old cost.
Legacy studies recover original path costs when their saved inputs are available.

For expansion studies, build final candidates with `preserve_existing=True` so
construction paths remain eligible. They are alternatives, not fixed routes.
Reusing costs cannot restore an edge deliberately omitted from the candidate set.
The Features service and its raw JSON chunk storage are unchanged by this policy.
