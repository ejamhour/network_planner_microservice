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
Jupyter controls/adapters are a separate, later layer; no `jupyter` import is
provided by this step. Every planning action remains available in the core SDK.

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
