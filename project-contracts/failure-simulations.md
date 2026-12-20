# Failure simulation report v1

Graph, Mesh and Cell expose three read-only POST operations under
`/projects/{project_id}/{planner}/solution/`. These require a solved project.

* `build-failure-scenarios` takes a positive integer `simultaneous_failures`
  (default 1) and `include_internal` (default false). SDK returns an ordered
  list of combinations of retained interface pairs, including unused alternates.
* `simulate-failures` takes `scenarios`, an ordered list of lists of interface
  pairs, plus `path_metric` and `network_metric` as for evaluate_paths.
  Either pair orientation is accepted. Duplicates within one set collapse.
  Unknown pairs fail the request. An empty outer list requests just the baseline.
  Each scenario starts independently from the saved parent sets.

On success the SDK atomically writes `failure_simulations.json` in the project.
The latest successful report replaces the previous one. No solution files change.
Link IDs are local to the report. Compare studies by endpoint IDs and equipment
IDs, not by row number. Paths are ordered from origin to root.

* Header — version 1, project_id, planner, solution_hash, path_metric,
  network_metric, equipment, links, baseline, simulations.
* equipment — equipment_id, equipment_type, device_id, traffic_units.
  Without attachments, one zero-demand entry per communication device uses
  the device ID as equipment_id. inventory_kind distinguishes this fallback.
* links — link_id, src, dst, kind, tech, metric. Internal links are always
  included in the inventory and may be explicitly failed.
* baseline (scenario_id 0) and each simulation (1-based in input order) —
  scenario_id, failed_links (link IDs), network, equipment_paths, link_loads.
* network — total_equipment, served_equipment, unserved_equipment,
  disconnected_equipment, rerouted_equipment, total_traffic, served_traffic,
  lost_traffic (new loss relative to baseline), maximum_weighted_load,
  bottleneck_links and network_score. Scores use surviving device paths only.
  No served paths yields a null score.
* equipment_paths — equipment_id, status (unchanged, rerouted, disconnected,
  previously_unserved), origin_interface, destination_interface, path (link IDs),
  hop_count, path_score, bottleneck_links. Missing routes have null endpoints
  and score. Local access has a zero-hop route. Shared devices share route
  scores but every attached item is counted separately.
* link_loads — link_id, status (active, unused, failed), equipment_count,
  traffic_units, weighted_load and bottleneck_count (equipment items limited
  by this link, counting ties). Weighted load is aggregate traffic times cost
  regardless of scoring metric. Unused and failed links have zero traffic.


## Named failure scenarios

Declare `failures = "failures.toml"` under `[files]` in scenario.toml before
project synchronization. The SDK sends the file with the project inputs.
After solving, call `cases = project.graph.load_failure_scenarios("failures.toml")`
and `project.graph.simulate_failures(scenarios=cases)`. Mesh and Cell use
the same methods. The load-failure-scenarios endpoint reads the declared
server copy by filename. Synchronize again after editing.

```toml
[[scenarios]]
name = "Combined outage"
description = "Two independent radios and one retained link fail together"
links = [["a:d0:i0", "b:d0:i0"]]
interfaces = ["c:d0:i0"]
devices = ["d:d0"]
```

Use unique names and at least one resource per table. Description is optional.
Each table starts from the baseline. Links fail in both directions. An
interface loses every incident link and external access. A device loses
all its interfaces. Reports include name, description, failed_interfaces
and failed_devices alongside the affected links and equipment paths.

For generated cases use `build_link_failure_scenarios()`,
`build_interface_failure_scenarios()` or `build_device_failure_scenarios()`.
Each accepts `simultaneous_failures` (default 1). The server accepts scopes
`links`, `interfaces` and `devices` on build-failure-scenarios.
Omitting scope preserves the legacy list of link combinations.

### Relative scenario weights

Each TOML scenario accepts an optional finite, nonnegative numeric `weight`
(default 1). At least one weight must be positive for a nonempty study.
Network divides each weight by the sum across the submitted scenarios,
excluding the baseline. Each simulation returns `weight`, `normalized_weight`
(fraction), `weight_percent`, `weighted_disconnected_equipment` and
`weighted_lost_traffic`. The last two are contributions to the report's
`weighted_averages.disconnected_equipment` and `weighted_averages.lost_traffic`.
Zero-weight scenarios still run. These weights never change routing or link load.
Use the same scenarios and weights for before/after comparisons.

### Failure score

Pass `failure_metric="weighted_traffic_loss"` to `simulate_failures` for the
weighted mean percentage of baseline served traffic lost. The default
`weighted_disconnection` measures the weighted mean percentage of baseline
served equipment disconnected. Smaller values indicate less disruption.
The score is null for an empty study or a zero denominator in either built-in.
The JSON retains the raw loads and weight fields for compatibility.

Network accepts named resources or inline TOML using the metric compiler.
For example, a custom metric can give equal importance to two losses.

```toml
version = 1
result = "metric"
[expressions]
metric = "0.5 * weighted_mean(lost_traffic_pct, weights) + 0.5 * weighted_mean(disconnected_pct, weights)"
```

The aligned vectors exclude the baseline. Available names are `weights`
(normalized), `disconnected`, `rerouted`, `lost_traffic`, `network_scores`,
`disconnected_pct`, `rerouted_pct`, `lost_traffic_pct` and `score_change_pct`.
Scalars are `baseline_served`, `baseline_traffic` and `baseline_score`.
Score change is 100 times the difference divided by the absolute baseline score.
Custom expressions requiring an undefined series fail validation, including
score changes when a route is unavailable for every device in any scenario.
The report shows a dash for undefined comparisons. The server returns
`failure_score` once per study and `disconnected_by_type` per scenario.
