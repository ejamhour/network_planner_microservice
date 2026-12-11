# Feature extraction paths and cache selection

Implemented by SDK v2 `project.graph.compute_metrics(...)`,
`project.cell.compute_metrics(...)` and `project.mesh.compute_metrics(...)`.
The network service selects the extraction path, caches raw values and evaluates
the scenario's metric. The SDK transfers requests and output files.

## Selecting the path

| `feature_group` | Features worker sequence on a cache miss | Available data |
| --- | --- | --- |
| `"full"` (default) | `POST /set_link`, `POST /prepare_profiles`, `GET /link_features` | Existing full extraction response, including propagation and environmental descriptors. |
| `"terrain_propagation"` | `POST /terrain_propagation` | `fspl` (dB), `dist_m` (m), `delta_diffra` (dB). |

These paths are alternatives. Terrain extraction does not call the full
preparation sequence. It prepares DTM only and reuses the existing propagation
formulas. It skips DSM, land cover, buildings, invasion analysis and additional
descriptors. Its separate engine preserves the worker's full-link inspection
state. It performs no building/rooftop height adjustment.

Choose a group supplying every dependency of the selected metric. There is no
automatic dependency inference, individual feature-name list, or automatic
fallback to full extraction. Missing descriptors are absent, not calculated
zeros. Selecting terrain does not modify the metric formula. For the reviewed
LTE 450 and Wi-SUN link-margin definitions using FSPL and delta diffraction,
terrain propagation supplies the required raw values. Other formulas must be
checked individually.

Groups are selected per compute request, for all RF candidates in that request,
not independently per technology. A hybrid graph whose metrics have different
dependencies needs a group satisfying all of them. Internal wired edges do not
require RF extraction. Metric definitions remain in the scenario/catalog or
`[files.metrics]`; `feature_group` is not a scenario antenna or metric-file field.

## Networking request

Worker endpoint: `POST /{user_id}/projects/{project_id}/{graph|cell|mesh}/metrics/compute`,
with session and project tokens. Optional request fields:

```json
{
  "feature_group": "terrain_propagation",
  "feature_cache_name": "terrain-data-v2",
  "geo_base_url": "http://features:8080",
  "batch_offset": 0,
  "batch_size": 20
}
```

`feature_group` accepts only the two values above. `feature_cache_name` defaults
to null and, when supplied, is 1–64 case-sensitive letters/digits/underscores/
dots/hyphens, starting with a letter or digit. HTTP model validation rejects
unknown groups, invalid names and unsupported fields with 422. Known extraction
or metric failures return `valid=false` with `metric_computation_failed`;
transport and unexpected server failures can remain HTTP errors.

With `edge_metrics=[{"src": "...", "dst": "...", "metric": 1.0}]`, the network
service accepts explicit candidate costs and bypasses feature extraction. This
does not populate the raw cache. Costs must cover every candidate before solve.

## Two independent cache choices

The group selects the calculation. The optional name selects a logical version
of its cached results; it never selects an endpoint or changes formulas.

| Group | Omitted name or `"default"` | Explicit name |
| --- | --- | --- |
| `full` | Original unnamespaced cache identity. | Named full cache. |
| `terrain_propagation` | Automatically named terrain cache, with terrain group identity. | Named terrain cache, still carrying terrain group identity. |

Full and terrain records cannot collide even with the same explicit cache name.
Internally, request options carry `_cache_name` for named records and
`_feature_group` for terrain records. These are networking metadata and are not
sent as extraction arguments. The default full path keeps old keys unchanged.

Keys also include the Features base URL, ordered endpoint coordinates, mounting
heights, frequency and extraction options. Changing a metric formula does not
change raw feature identity. Changing the service URL can miss existing records.
A new name forces misses in that namespace while preserving the old values;
returning to an old name reuses them. There is no TTL or automatic refresh of
records that were fetched from an older geographic dataset.

Both groups and all names share the existing
`outputs/features/index.json` plus immutable chunk files. There is no directory
per name or cache format-version change. See
[incremental checkpoints](feature-checkpoint.md) and [record fields](features.json.md).

## Batching, persistence and recovery

A core SDK call computes one batch; no `batch_size` means all candidates.
Continue using `batch.next_offset` until `complete=true`. Keep group and cache
name unchanged throughout that sequence. To change either, restart at
`batch_offset=0`. The server rejects changing either on a later batch to avoid
mixing costs. Recompute complete costs and solve after changing the group,
cache version or metric definition; do not treat the old solution as current.

Each feature-producing operation publishes its incremental cache and planning
checkpoint. SDK v2 saves required output files and its completion receipt before
returning. `get_metrics()` reads current costs without contacting Features;
`get_result()` reads a saved result, not raw cache data. Raw-cache reuse alone
does not restore candidate/metric/solver state.

On `OutputDeliveryError`, call `project.recover_operation(error.operation_id)` to
finish saving the same outputs. This does not rerun extraction. For reopening,
use [project restoration](project-restoration.md); cache-only transfer between
studies is `destination.restore_features_from(source)`. Restored records retain
group/name identity. Never add generated cache chunks to `[files]` as inputs.

## Direct Features API

After normal Features hub registration, worker paths use `/{session_id}` and
`X-Token`. The terrain worker accepts:

```json
{
  "tx": {"lat": -25.4, "lon": -49.2},
  "rx": {"lat": -25.45, "lon": -49.25},
  "tx_ha": 52.0,
  "rx_ha": 7.0,
  "freq_mhz": 450.0
}
```

Coordinates must be distinct, finite and within geographic ranges. Heights
are finite metres above ground, default 7; frequency is positive finite MHz,
default 900. Extra body fields are rejected. Success uses
`{"status":"OK","kind":"json","data":{...}}`. Engine failures use the existing
error envelope and must not be treated as successful feature data.

Deploy the updated Features service before selecting this group. The hub's own
OpenAPI document is not the worker's route inventory. Direct SDK usage is
documented in the [Features SDK guide](https://github.com/ejamhour/planning_service/blob/main/client_sdk/README.md#optional-terrain-propagation-path).
