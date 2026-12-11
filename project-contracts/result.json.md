# Planning result reference

`result.json` contains the `data` object from the result export endpoint.
It can be loaded by a notebook viewer or read directly by another tool.

| Field | Meaning |
| --- | --- |
| `working_crs` | The coordinate reference system for projected `x` and `y`, when present. |
| `counts` | Counts of sites, routing nodes, candidate edges, metric edges, and planned nodes and edges. |
| `rpl_nodes` | Interfaces considered by the planner. `node_id` identifies the interface. `site_id` and `device_id` identify its containing site and device. |
| `interface_inventory` | Interface records with an `enabled` flag, including disabled interfaces. Older saved results may lack this inventory. |
| `attached_equipment` | Device-associated equipment records: equipment_id, equipment_type, device_id and preserved descriptive columns. Modern project outputs include an array, empty when no inventory is declared. Older artifacts may omit it. |
| `antennas` | Antenna profiles keyed by antenna ID. Older saved results may omit them. |
| `candidate_edges` | Candidate links offered to the planning stages. `src` and `dst` refer to interface IDs. `distance_m`, where present, is distance in metres. |
| `metric_edges` | Scored edges with a `metric` value. Its interpretation depends on the metric configured for the technology. |
| `planned_nodes` | Routing nodes in the exported solution. `parent` identifies the next interface toward an access when assigned. `rank` describes the node's accumulated path rank. `connected` reflects the device's initial connectivity. |
| `planned_edges` | Links selected in the solution, with `src`, `dst`, and the edge `metric`. |
| `edge_features` | Optional raw feature records included when requested at export. |
| `evaluation` | Optional evaluation included when a rank threshold is supplied at export. |

Join by identifier when building a viewer. Several interfaces can share a
device or site. Use `interface_inventory` or `rpl_nodes` together with the
planned topology when showing unserved sites.

See the [saved Wi-SUN result](../examples/projects/graph_planner_wisun/result.json)
for a populated example.

## Mesh Link proposal

`mesh_search` identifies the source and destination interfaces, selected
`node_path`, proposed `repeaters`, `path_cost`, and whether every segment
meets the threshold. `mesh_candidates` contains the explored graph for
inspection. Use `planned_nodes` and `planned_edges` for the proposed path.
A proposal can report that its segments failed the threshold.

## Mesh Network and resume

`mesh_network` describes the expansion phase, fixed and required
interfaces, repeater selection and use, and the study history. For a solved
network, `unserved_interfaces` identifies required interfaces missing from
the solution. During a paused expansion, the report contains status,
fingerprints, pending interfaces, and the latest iteration needed to
continue the study.

The SDK may save older iterations and detailed studies under
`mesh_iterations/`, leaving relative `artifact` references in the main
result. Keep the project result and referenced files together for offline
inspection. When present, `mesh_expanded/` and `mesh_solution/` contain
derived scenario and result snapshots. The scenario embeds the sites. A
companion node CSV in a snapshot serves as an inventory.

## Installed topology and derived projects

An installed project writes `result.json` from the declared topology.
Its planned nodes and edges are read by path diagnosis, reconfiguration,
and installed link replanning. The installed scenario remains a companion
input. Attached equipment and diagnosis data may be added for a view, so
read the corresponding artifacts when a workflow needs them.

An extension that selects devices by solved rank or preserves installed
topology also reads the source result. Keep that result with the source
scenario and node inventory. See the [extension recipe](extension.toml.md)
and [replanning recipe](replanning.toml.md).

## SDK v2 Mesh execution provenance

SDK v2 Mesh solve and unused-repeater pruning save `result.json` automatically.
`project_run.planner` is `mesh`; its parameters bind the input/compiled identity,
candidates, costs, metric history, effective placements and solve options, plus
Mesh expansion identity, controls, selected repeaters and pruning state. A
changed retained graph or pruning phase cannot reuse the pre-pruning result.
`mesh_network.phase` distinguishes solved/pruned output. Expansion evidence and
selected/used/removed repeater lists remain available alongside final topology.
Raw features use separate chunks rather than being duplicated into this result.

## Attached equipment for independent viewers

Modern project solve/prune results, Mesh stage reports and planning checkpoints
carry `attached_equipment`. Join each record's `device_id` to the interface's
`device_id`; several interfaces on one device share the same equipment inventory.
Do not create extra RF interfaces/links for these records or infer traffic totals
from them. Extra fields, such as `traffic_units`, retain their supplied values.

A missing field in an old artifact means the inventory is unavailable, not that
no equipment exists. Modern empty arrays mean no attached inventory was declared.
Reusable older results can gain this metadata on the next solve operation without
repeating the solver; the updated artifact is delivered normally.


## Saved path/network scores (SDK v2)

After `project.<planner>.evaluate_paths`, `result.json` also contains
`path_metric`, `path_scores`, `path_details`, `path_origins` and
`network_evaluation`. See [path-evaluation.md](path-evaluation.md) for scoring,
traffic aggregation, persisted summaries and the distinction from optimization.
These fields evaluate a solved preferred tree; unserved devices do not enter
the served-path average. They do not change the saved ranks or parent choices.
