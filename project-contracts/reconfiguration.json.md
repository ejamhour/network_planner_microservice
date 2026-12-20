# Saved network selections

## Confirmed reconfiguration

Installed-network review requires a tree with one parent per non-root
interface. Each installed link must run from the solved primary parent
to its child. Multiple incoming links to the same interface are rejected,
even if the solver selected only one primary parent.

The preview follows primary parents to identify descendants and checks
connectivity using the installed links left after removal. It does not
simulate switching to alternate parents. This restriction applies to
reconfiguration regardless of the planner or radio technology.

The SDK v2 review widget previews selections locally from the saved result
and diagnosis. Only confirmation submits the requests and explicitly chosen
repeaters to Network. Network validates the source and recomputes the impact.
The SDK saves the confirmed document only if that impact matches the preview.

The installed-network review writes `reconfiguration.json`. Generate it
by reviewing the installed result and confirming the selected removals.
The SDK checks the saved decisions against the current source topology when
it loads the file.

| Field | Meaning in the saved version 2 document |
| --- | --- |
| `format` | `cisei-network-reconfiguration` |
| `version` | `2`. The loader also supports confirmed version 1 documents. |
| `confirmed` | Must be true for a saved selection. |
| `source` | Source project identifiers and fingerprints used to detect changes. |
| `connectivity` | Optional list of standard `net.connectivity` rules for the destination. |
| `requests` | Selected installed links and removal modes. |
| `remove_links`, `remove_devices` | Removals calculated from the reviewed requests. |

SDK v2 project creation consumes confirmed selections. If the
source changes or the saved removals disagree with the recalculated impact,
review and confirm the selection again.

### Creating a project from a confirmed decision (E13_02)

`create_reconfigured_project(source, destination)` uses two project names in
the same workspace. The source can be closed. Network validates the compiled
scenario, installed result, evaluation and confirmed selection through
`POST /calibration/reconfiguration/create-project`. It applies link and
subtree removals together. Only explicitly selected eligible repeaters
are removed. Attached devices and links inside disconnected components
remain unless the decision explicitly removes those links.

The SDK writes ordinary project inputs. These include `scenario.toml`,
`nodes.csv` when profiles can reproduce the surviving equipment, and
`attached_equipment.csv` when present. More complex sites stay inline.
An existing destination `poles.csv` is referenced as a standard pole
inventory. Identical inputs are reusable. Choose a different destination
when generated inputs change. No solution or active session is copied.

Open the new project normally. E13_02 uses Mesh expansion with
`preserve_planned_links=True` from the first batch and keeps existing
candidates at final construction. Omitting `connectivity` inherits the source rules.
An empty list clears them. A nonempty list replaces them in order.
Pass the rules to `review_reconfiguration` or `preview_reconfiguration`.
Confirmation saves the reviewed rules. Network validates them on confirmation
and reload. They have no effect on the diagnosis or removal preview.

E13_01 supplies the following field for E13_02:

```json
{"connectivity": [{"kind":"rf", "tech":"ge_mesh", "source":"any", "destination":"any", "degree":3}]}
```

Final generation applies these rules across all surviving radios and new
repeaters. Empty rules add no alternatives in preservation mode. Each preserved component must be a tree
with at most one external access. Expansion can connect any eligible radio
in an isolated component to a reachable relay. Preserving the physical
links permits changes in parent direction and recalculation of costs.
Removed links are absent from the starting network, not permanently banned.

## Redundancy selection

`redundancy_selection.json` records a selected site and interface,
the active sites, and the source result's SHA-256. It is produced by
`PlanningProject.save_redundancy_selection()` and accompanies the E07
dependency review. See the [saved E07 selection](../examples/projects/e07_ge_mesh_original/redundancy_selection.json).
