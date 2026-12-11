# Local HTML viewers

These read-only viewers consume saved artifacts. They do not synchronize, plan,
fetch features or call a planning API. `NetworkView` and `ProposalView` are the
self-contained SVG renderers. The alternative `VisNetworkView` loads its
JavaScript engine from a CDN; its saved network data remains embedded.

## Imports and use

```python
# API and file IO only; importing this does not import UI.
from cisei_planning_sdk_v2 import PlanningClient

# Explicit optional presentation import. No Jupyter dependency.
from cisei_planning_sdk_v2.ui import NetworkView, ProposalView

network = NetworkView.from_project(project.path)
network.save_html(project.path / "views/network.html")

proposal = ProposalView.from_project(project.path)
proposal.save_html(project.path / "views/proposal.html")
```

Open the exported files in a browser. A viewer also provides `_repr_html_` for
display by a compatible host without importing a notebook package. Dedicated
Jupyter controls/adapters are implemented in the optional
`cisei_planning_sdk_v2.jupyter` package. They are separate from these read-only
renderers; every planning action remains available in the core SDK.

SDK v2 notebooks present reports through viewers. `MetricsView` accepts a
metric response or saved `result.json`. `EvaluationView` accepts an evaluation
response or saved `evaluation.json`, including Cell service and load. The JSON
artifacts remain available for users to open directly.

## Latest-network view

`NetworkView(source, title=...)` accepts a saved result/report dictionary or a
JSON file path. Graph and Cell result files can be supplied directly. For Mesh,
the viewer uses `mesh_network.latest_network` when available, including paused
batches; it does not choose a historical iteration.

`NetworkView.from_project(folder)` specifically reads the modern Mesh checkpoint
and `outputs/mesh_preparation.json`. It refuses other planner checkpoints instead
of guessing which old result file is current. It neither fetches nor inspects
server state.

Layout: stage and record counts above; display controls; projected-coordinate
diagram with selection details on the right; searchable interface/link tables
below. The diagram supports zoom/pan, saved parent-path highlighting, optional
candidate links and labels. Co-located interfaces have a grouped marker and
remain individually selectable. Search filters the records while retaining
network context in the diagram. Tables are paginated.

Colors describe saved connectivity and repeater roles, not link quality.
Coordinates are used as supplied: missing projected coordinates leave records
inspectable in the table rather than invoking coordinate conversion. This is
a diagram, not a geographic basemap or calculated coverage prediction.

## Shared vis-network viewer and Rank layout

Implemented in SDK v2; reviewed against source on 2026-12-08.
`VisNetworkView` is a shared renderer for Cell, Graph and Mesh artifacts, not
technology-specific UI. Its constructor is:

```python
from cisei_planning_sdk_v2.ui import VisNetworkView

view = VisNetworkView(
    result_path, layout="rank", title="Solved network",
    solution_controls=True, edge_threshold=2.0,
    technology_labels={"ge_orbit": "GE Orbit"},
)
```

`source` accepts the same saved network dictionary/JSON path as `NetworkView`.
Optional `attached_equipment` supplies presentation data. `from_candidates(report,
network=None, metrics=None, **kwargs)` produces a candidate snapshot with empty planned-node
evidence. Mesh candidate responses omit geometry; supply its saved
`outputs/mesh_preparation.json` through `network` to reuse the local inventory.
The viewer overlays the candidate edges without retaining solved parents/ranks,
and never compiles a scenario or fetches a server result for geometry.

| Layout | Availability | Placement |
| --- | --- | --- |
| `topology` (default) | Candidate and solved views | Deterministic schematic positions, internal-interface grouping, draggable nodes. |
| `geographic` | Candidate and solved views | Saved projected x/y, fixed node positions; not a basemap. Missing-position interfaces remain in records. |
| `rank` | Saved planned-node records containing at least one finite nonnegative calculated rank | Vertical position proportional to calculated interface rank; zero at the top. Parent-aware horizontal placement reserves nearby label footprints. Positions are fixed. |

The layout selector exposes Rank only when that saved calculated evidence exists.
Explicit `layout="rank"` without it raises `ValueError`; candidate factories
cannot enable it. The payload reports `rank_layout_available`. Initial inventory
rank is never substituted. Unknown/unreachable interfaces occupy a separate band
below the largest finite rank. Saved ranks belong to interfaces, not an inferred
equipment aggregate. Selecting another displayed parent does not recompute saved
ranks or rerun a solver. Large outliers can compress the display; zoom/filter as
needed. These are schematic positions, not geographic or service predictions.

The Rank algorithm is a shared presentation asset `_rank_layout.js`; no planner,
project or technology-specific notebook implementation is needed.

`technology_labels` maps internal technology keys to display strings. Omitted
keys retain defaults (`wisun` displays as Wi-SUN; other keys are uppercased).
An alias changes presentation only: it does not change scenario technology,
profiles, connectivity or metric keys. `show_graph_candidates` and
`show_graph_solution` forward this mapping to the same renderer.

Radio-technology and internal-link filters change visibility only; isolated
interfaces remain visible. Links are selectable in all layouts. A screen-space
nearest-segment fallback uses an 8 CSS-pixel tolerance, respecting visible
endpoints/links; node hits take priority. Co-located endpoints have no visible
segment to hit and can be inspected through the records table. Geographic and
Rank modes disable node dragging, not link selection.

With `solution_controls=True`, parent-priority selection and per-node parent
choices inspect retained alternatives. `edge_threshold` is a finite nonnegative
initial viewer threshold (default 2.0): changing it updates link-quality colors,
evaluation and status, not candidates, saved ranks, metrics or solving criteria.
Link metric and accumulated interface rank remain distinct. Without a metric,
the view marks quality unavailable rather than fabricating a value.

Generation reads local artifacts and does not contact a planning/Features API.
The browser downloads pinned, integrity-checked vis-network 9.1.2 from cdnjs;
**Loading vis-network from CDN** is its loading status. The library is not
bundled for offline rendering; `NetworkView` remains the self-contained SVG
alternative. Project records are embedded locally, not sent to the CDN.
Recreating the display picks up renderer updates; no planning recomputation is
required. Old exported HTML and notebook outputs retain their original code.

## Original configuration and Mesh construction steps

`VisNetworkView.from_configuration(compiled_scenario_path, **kwargs)` reads
resolved original equipment only. It maps canonical interfaces to drawing nodes,
uses saved site x/y coordinates, and labels connected roots/POPs, routers and
non-relaying leaves. It creates no candidates or solved links, does not load
sibling result evidence, and does not install optional pole inventory. It makes
no planning calls and offers no Rank layout from initial inventory ranks.

`from_candidates(..., metrics=metric_report)` may attach a previously computed
metric response to a candidate diagram without recalculation.

`MeshExpansionView` subclasses the shared vis-network renderer and accepts a
saved Mesh report/path. `MeshExpansionView.from_project(project.path)` reads the
current saved Mesh checkpoint/report. Its construction summary displays status,
cumulative construction steps, pending required interfaces, selected repeater
count, each studied source, selected parent, number of parent trials and outcome.
Text values are escaped; no new search or historical iteration selection occurs.
The diagram is the latest accepted construction network, distinct from the final
candidate/metric/solve pipeline. `max_rounds=1` in the ordinary Mesh SDK exposes
one required-interface study per call; a study can add multiple repeaters.

## Optional notebook panels

`cisei_planning_sdk_v2.jupyter.panels` organizes implemented controls by workflow:
`BasePlanningPanel` shares widget rendering, display, scheduling and report
validation; `CellPlanningPanel` specializes Cell actions and saved-state recovery;
`HybridPlanningPanel` specializes replacement preview/preparation and Graph
operations. They reuse these viewers rather than define a renderer per technology.
Existing `jupyter.cell_panel` imports remain compatible.

Panels own replaceable output tabs. Navigation performs no planning; earlier
views remain snapshots, not rollback points. Loading saved views retrieves current
artifacts without generating candidates, computing metrics or solving. Hybrid
Open phase 2 also loads available saved views. Preparation is separate, and
changed existing phase 2 inputs require the explicit backup/replacement option.

## Proposal view

`ProposalView(source, network=..., decision=None, title=...)` accepts the version
1 saved Mesh proposal and an explicitly supplied accepted network. Decision
metadata is separate: the immutable proposal document does not change when a
user applies or discards it. Without decision metadata the state is labelled
unknown rather than inferred.

`ProposalView.from_project(folder)` follows the current local
`outputs/mesh/proposal.json` pointer and compares its proposal with the latest
local Mesh stage report. The pointer must remain within the project folder and
its proposal identifier must match the document.

Layout: source, parent and saved decision above; saved search evidence and
parameters; a comparison overlay with unchanged/current-only/proposed-only
links; current/proposed display switch; shared selection details and tables.
An unavailable proposal shows its saved evidence and the accepted network.
An applied/discarded proposal is labelled accordingly. Comparisons always use
the supplied current network; they do not reconstruct an earlier before-state.

There are no Propose, Apply, Discard or batch execution buttons. Those belong to
the optional controls layer and call public SDK methods.

## Snapshot and file ownership

Constructing a viewer captures a local snapshot. Recreate it explicitly after
new artifacts have been delivered. Neither an existing Python object nor an
exported HTML file automatically tracks later server/client changes. A pending
file delivery means the local view still represents the previous saved state.

`to_html()` returns a standalone document. `save_html(path)` atomically writes
a separate `.html`/`.htm` presentation file and returns its path. These exports
are not automatically uploaded as project inputs. No original source file or
JSON artifact is rewritten. Raw features, compiled scenarios and construction
history are not embedded.

Implementation checks cover artifact selection, safe JSON/text embedding,
offline file generation and import separation. Browser layout and notebook
acceptance remain to be reviewed with representative projects.

## Alternative vis-network renderer

```python
from cisei_planning_sdk_v2.ui import VisNetworkView

view = VisNetworkView(project.path / "result.json", layout="topology")
view.save_html(project.path / "views/network_vis.html")
# For an ongoing modern Mesh workspace:
# view = VisNetworkView.from_project(project.path)
```

This uses the same browser engine used by PyVis, directly from the CDN. The SDK
does not depend on or import PyVis, NetworkX or IPython. Python generation makes
no network request. The browser loads vis-network 9.1.2 from a pinned cdnjs URL
with SHA-512 integrity verification, anonymous cross-origin loading and no
referrer. No library bytes, fonts or Bootstrap assets are bundled with the SDK.

The default topology layout uses library physics and overlap avoidance to spread
interfaces for readability, then stops the simulation. It is schematic. Nodes
can be dragged, layout can be spread again and zoom/pan/fit are library controls.
These positions are not persisted to project inputs. Geographic mode uses the
saved projected coordinates and disables node dragging; co-located interfaces
may still overlap there. Missing-coordinate interfaces remain in the table.

Both modes support node/link selection, saved parent-path highlighting, labels
and searchable paginated records. Selection shows supplied metrics, ranks and
installation metadata without solving or calculating new network facts.

The browser needs access to the CDN. If loading fails, the page reports it and
its embedded record tables remain inspectable. There is no automatic fallback
download or planning call. Keep the existing `NetworkView` export separately
for offline SVG inspection. The alternative is currently a network viewer;
proposal comparison remains in `ProposalView`. Browser/notebook acceptance is
still a user review step; code-level adapter checks do not replace it.

## Attached-equipment outlines and details

Radios with device-associated equipment use a purple outline. Planner-added
repeaters retain brown outlines; connectivity fill colors are unchanged. Node
selection shows equipment ID, type and supplied descriptive fields (including
traffic units when present). Multiple interfaces on the same device share this
list. The viewer does not calculate traffic demand or add equipment to the RF graph.

Modern result/stage JSON carries `attached_equipment` automatically. For an older
result only, the caller can explicitly provide local display records or a CSV:

```python
view = VisNetworkView(
    project.path / "result.json",
    attached_equipment=project.path / "attached_equipment.csv",
)
```

This optional reader preserves CSV values for presentation; authoritative project
validation remains server-side. The same argument is available on `NetworkView`.
Missing inventory is labelled unavailable, rather than claiming no equipment.

Node inspection shows **Parent-link metric** alongside the saved parent and
accumulated rank. It uses the matching saved planned edge, regardless of endpoint
ordering; it does not subtract ranks or calculate a new metric. Zero remains a
valid value. A missing edge/metric is labelled unavailable; a node without a
saved parent is labelled accordingly. The complete saved record includes the
matched parent edge for additional fields.

## Read-only viewer and optional records table

The HTML remains a viewer: no replanning toolbar, proposal execution or API
connection is provided. Active replanning uses the separately imported Jupyter
`LinkReplanningControl`. Its proposed-link and current-network displays use
vis-network; exported HTML remains read-only.

The vis-network records table starts hidden. **Browse interfaces and links**
opens it; the same toggle or **Hide table** closes it. The canvas and info panel
use a larger responsive height while the table is hidden and give space back
when it opens. Selection, zoom and view centre are preserved during resizing;
toggling does not fit the graph or restart its layout.

Typing a record search opens the table to show results. Node/link inspection,
attached-equipment outlines, parent-link metrics and label behavior remain
available. The standalone HTML and saved project data remain independent of
server availability, except for loading the pinned CDN renderer itself.

### Omitted viewer sources and project ownership

The most recently opened SDK v2 Project supplies default local sources. Core
network viewers and MeshExpansionView accept an omitted source or a Project
object; `from_project()` accepts an omitted folder or a Project. Configuration
views default to compiled_scenario.json; Mesh network views use the standard
mesh_preparation.json; Graph/Cell use result.json, selected by checkpoint planner
rather than modification time. PathEvaluationView defaults to result.json.
Edge-only Mesh candidate reports can resolve geometry from that same project.
Explicit files, reports and project folders remain supported and take precedence.
Closing the default project clears it. Omitted calls without a default fail with
instructions to open or supply a project. These defaults are process-local viewer
selection, separate from immutable service connection settings; no service call,
compilation, planning or output mutation occurs during resolution. For multiple
simultaneous projects, supply the Project explicitly.

### Notebook opening feedback

With SDK context `debug=True`, opening helpers report current stage, stage
duration, cumulative elapsed time and a ten-second heartbeat while blocked.
The default `debug=False` suppresses those diagnostics but retains local timing
records and visible failure messages. Networking worker startup is separated
from saved-state activation using the existing read-only worker `/projects/active`
route. Restoration, compilation and proposal-recovery stages appear only when
required. Successful opens expose local `opening_timings` and
`opening_elapsed_seconds` on the Project. Feedback does not run construction or
compute metrics and does not alter checkpoint state.

### Activation debug breakdown

`project.activate(debug=None)` inherits the client's SDK context debug flag;
explicit True/False overrides it. `POST P/activate?debug=true` adds optional
`activation_timings` (total elapsed seconds and aggregated nested stages with
names, depths, call counts and elapsed seconds). Without debug this field is
omitted. The notebook opening helper prints these details only in debug mode;
the Project retains the last returned breakdown as `activation_timings`.
Repeated phases are aggregated by nesting path and parent times include children.
Diagnostics are request-local, not checkpoint state, and preserve activation's
existing validation/recovery behavior. See the [measured e06 activation profile](../client_sdk_v2/docs/activation-performance.md).
