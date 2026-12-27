# Planning SDK v2

An independent thin SDK for server-managed projects. The original SDK remains
under `client_sdk/`, using the unchanged `cisei_planning_sdk` import and legacy
notebook workflows. This package has a separate distribution/import name so
both can be installed in the same environment.

```text
client_sdk/       cisei-planning-sdk       import cisei_planning_sdk
client_sdk_v2/    cisei-planning-sdk-v2    import cisei_planning_sdk_v2
```

Install the new source package for development:

```sh
pip install -e ./client_sdk_v2
```

## Documentation map

- [Activation profiling](docs/activation-performance.md): debug stage breakdown and measured e06 restoration bottlenecks.

- [Shared SDK context](docs/context.md): configure service endpoints/timeouts once; explicit arguments override defaults for planning and inspection.

- [Working replacement-set TOML example](examples/replacement_sets.toml): named
  original SQL sets, reusable views and ordered equipment-instance transitions.
- [Feature extraction guide](docs/features.md): full/terrain paths, core
  `compute_metrics` arguments, notebook batches, named caches and recovery.
- [Project contracts](../project-contracts/README.md): input files, execution,
  generated outputs and restoration.
- [Antenna profiles and tuning](../project-contracts/antenna-placements.toml.md#profile-controlled-auto-tuning):
  `auto_tune`, placement precedence, ordered working layers and consolidation.
- [SQL replacement contract](../project-contracts/replacement-sets.md): SDK-only
  existing-network redesign and derived project preparation.
- [AI-assisted replacement design](docs/replacement-design.md): query patterns,
  preview review and technology-design workflow.

For notebook helpers and panels, install `pip install -e './client_sdk_v2[jupyter]'`
from the repository root. Use the same Python environment as the notebook kernel;
restart an already running kernel after installing/upgrading dependencies.

## Implemented workflow

```python
from cisei_planning_sdk_v2 import PlanningClient

client = PlanningClient("http://planning-hub:8080", workspace="/path/to/workspace")
project = client.open_project(client.workspace / "projects/example")
sync = project.sync()
validation = project.validate(raise_on_error=True)
restoration = project.restore(if_available=True)
build = project.build(if_needed=True, raise_on_error=True)
activation = project.activate(raise_on_error=True)
# Run planning operations here.
project.close()
```

The workspace directory must exist; its project subdirectory can be empty and
is created when opened. `Project.path` is the local folder. Server credentials
are saved privately in `.session.json`. Opening resumes an open session by
default. A closed session or a new folder gets fresh server storage. An
unsuccessful resume raises an error. Use explicit `mode="new"` or
`mode="resume"` only to override this behavior.

When continuing a solved study, use `project.restore(require_planning=True)`
and omit the build call. This prevents starting over without the required
checkpoint. For ordinary inputs, optional restoration can recover saved
work or leave compilation to `build(if_needed=True)`. Before a fresh build
this option backs up existing generated files under `.outputs/rebuild-backups`.
On resume with an undecided Mesh proposal, default sync reports a skipped
upload and retrieves the proposal. Decide it before syncing local edits.

Opening does not upload files or compile. Explicit sync transfers raw inputs
selected by scenario.toml's `[files]` list, preserving relative paths. It does
not delete server files or invoke validation/planning. See the
[storage/recovery contract](../project-contracts/project-session.md) and
[sync contract](../project-contracts/upload-manifest.md).

## Boundary

Dependencies are requests and tomlkit only. There are no imports from the old
SDK or cisei_lib, and no local profile expansion, scenario compilation, metric
evaluation or planner implementation. Optional local viewers and Jupyter tools
are implemented in `ui` and `jupyter`; they read delivered artifacts. Optional
`authoring` helpers prepare derived inputs locally without compiling or solving.

Validation checks uploaded files on the server without syncing or compiling.
Its report contains valid, stage, issues, project_id, input_revision and input_hash.
Input issues are returned as data; authentication/transport failures raise exceptions.

`project.build()` now compiles uploaded sources on the server and returns a
structured report. Check valid and issues. Syntax errors have stage
input_validation; construction feedback has stage scenario_build. Warnings
allow publication, while errors preserve the previous compiled artifact.
The saved build report includes the input revision/hash. Build never uploads
local changes implicitly or starts a planner.

After a successful build, call `project.activate()` to load the saved artifact
without recompiling. This lazily registers a user session and starts its worker.
One user worker holds one active project. Repeated activation of the same current
project reuses its in-memory state. Another project's activation raises
`ActiveProjectExists`; the caller/UI/agent must prompt for explicit close.
Opening another folder through that connected client also raises this condition.
The SDK never prompts or closes the active project automatically.

`project.py` defines the public project interface and session metadata.
`project_lifecycle.py` groups the local file operations for input sync, saved
artifact restoration and explicit close.

Call `project.close()` to verify already-saved local inputs, output artifacts
and completed receipts, release planner/features resources and delete the server
project directory. Close downloads nothing. Missing files or pending operations
block deletion; recover the producing operation first. Cleanup failures are
retryable, including after a lost reply. Local files remain and `.session.json`
is marked closed. Reopen normally, sync, restore and activate.
The same user worker can then serve another project. Timeout/reset preserves
server storage and permits ordinary resume/activation. See the
[close contract](../project-contracts/project-close.md).

After activation, generate and inspect candidates explicitly:

```python
report = project.graph.build_candidate_edges()
if report["valid"]:
    candidates = project.graph.get_candidate_edges()
else:
    print(report["issues"])
```

Project owns only local files and lifecycle: sync, validate, build, activate and
close. Planning operations live in separate thin interfaces:

- project.graph: static Graph candidate generation/inspection.
- project.cell: Cell candidate generation/inspection, including primary_tech,
  sector_aware, limit_m and degree, plus profile-controlled sector tuning.
- project.mesh: Mesh network repeater addition and candidate generation/inspection.
  A two-endpoint link project uses ordinary Mesh; no separate link-project call
  is planned. Manual link-redesign proposals belong to the advanced operations.

The interfaces select the planner automatically; no planner argument is accepted
by their candidate methods. Graph and Mesh accept preserve_existing; Cell also
accepts its specific options. Existing server implementations are reused. Graph
is an independent planner, not a preparation stage for Cell or Mesh. Accessing
an interface performs no network request or worker allocation.

Only one candidate graph lives in the active worker. Generating with another
planner replaces that graph; inspecting through the wrong interface returns
candidate_planner_mismatch rather than returning a different planner's results.
These interfaces do not create three independent in-memory planning sessions.

Mesh requires repeater preparation before Mesh candidates:

```python
preparation = project.mesh.add_repeaters(geo_base_url="http://features-service:8080")
if preparation["valid"]:
    candidates = project.mesh.build_candidate_edges()
```

The server reads saved mesh/network controls and the referenced pole CSV; SDK v2
does not read TOML or poles for this call. Explicit control arguments override
mesh.network, which overrides mesh. The features URL may be omitted when the
server environment supplies it. This synchronous call returns valid/stage/issues,
input identity and result. It performs the existing feature-backed repeater search;
final candidates, metric evaluation and solving remain explicit. Completed Mesh
preparation, candidates, metric batches, solved and pruned state are checkpointed
and saved automatically.

After candidate generation, Mesh exposes the same explicit execution methods:

```python
metrics = project.mesh.compute_metrics(geo_base_url="http://features-service:8080")
if metrics["valid"] and metrics["complete"]:
    solution = project.mesh.solve()
    if solution["valid"]:
        final = project.mesh.remove_unused_repeaters()
```

get_metrics(), get_solution(), get_result() and save_result() are available under
project.mesh. Solve and pruning save the complete result.json, effective antenna
placements and checkpoint automatically; save_result is an optional retrieval or
copy. Final results include mesh_network with expansion evidence, required and
unserved interfaces, selected/used/removed repeaters, and solution scenario/nodes.
The separate outputs/mesh_preparation.json report is updated at each Mesh stage;
its retained name does not mean it stops at preparation.

The server supplies Mesh defaults: metrics use both directions (maximum cost),
assume_symmetric_features comes from the prepared Mesh settings unless overridden,
and solve uses the prepared segment_threshold when max_edge_metric is omitted
or None. Graph/Cell retain their own defaults. No TOML defaults are interpreted
in the SDK. Explicit bidirectional=False and numeric solve limits are supported.

Pruning is a separate call after solve. The existing Mesh operation removes only
unused proposed repeaters and solves the retained graph once with the previous
solve options. It preserves required sites/accesses, source inputs and expansion
evidence. A repeated pruning call reuses the saved result. Activation and
new-server restoration preserve solved/pruned graphs without search or solving.
Recomputing metrics on a pruned graph is also a resumable ongoing stage.

Advanced batches/progress, automatic retries and separately saved redesign
proposals are specified in the [step 5.1 contract](../project-contracts/mesh-operations.md);
their server/SDK/UI integration remains pending. Two-endpoint link projects use
ordinary Mesh, rather than another link-project API.
For long searches, configure the client's timeout to suit the deployment.

Successful candidate reports contain valid, stage, input identity, counts,
candidate_edges and diagnostics. An empty graph is valid with the existing
no_candidate_links warning in diagnostics. Inspection never rebuilds candidates.
Missing activation/graph, stale active inputs, and busy background work return
valid=false with structured issues. Invalid HTTP option shapes remain HTTP 422;
another active project raises ActiveProjectExists. No features are fetched,
scenario compiled, result file written or solver started by these methods.

## Graph metrics, solve and results

After activation and Graph candidate generation, the remaining core Graph calls
belong only to project.graph:

```python
metrics = project.graph.compute_metrics(geo_base_url="http://features-service:8080")
if metrics["valid"] and metrics["complete"]:
    solution = project.graph.solve(parent_set_size=1)
    if solution["valid"]:
        saved = project.graph.save_result()  # Writes local result.json.
```

compute_metrics can instead accept edge_metrics=[{src, dst, metric}, ...] to
provide explicit costs without contacting features. Supplied costs must refer
to unique generated candidates and be finite/nonnegative. get_metrics() inspects
current costs; get_solution() inspects the current successful solution.

With batch_size, compute_metrics processes one batch. Pass batch.next_offset as
the next batch_offset until complete is true. The SDK performs no metric
evaluation. Incomplete or failed metric computation blocks solve. Generating
candidates again clears Graph execution state; changing metrics clears current
solution readiness. Graph, Cell and Mesh directly inherit the same
PlanningOperations base in planners/common.py. All three explicitly bind
the shared metric/solve/result functions as methods, keeping one implementation
without an intermediate execution class. Each planner uses its own execution
endpoints; Mesh also owns repeater preparation and pruning.

solve persists result.json atomically on the server. The result retains the
existing Graph output structure and adds project_run metadata: input identity,
execution parameters and parameter_hash. An identical solve reuses the saved
execution and returns reused=true; changed costs/candidates/options do not.
Only the latest successful execution is kept, not a history of every parameter
combination. Failed publication preserves the previous saved artifact.

get_result(parameter_hash=None) retrieves the latest successful server output
without activating or even registering a worker. An optional parameter_hash
requires an exact execution match. Input changes make the prior artifact stale
without deleting it. Worker timeout/reset preserves server results. Explicit
close deletes verified server storage after checking local delivery; reopen and
restore local artifacts into a new server project to continue after close.
Retrieval does not restore candidates, metrics or solver objects.

save_result(path=None, parameter_hash=None) retrieves that output and atomically
writes it locally (default: project folder/result.json). It returns the retrieval
report with local_path added on success. Invalid retrieval reports do not write
a file. Solve already saves result.json automatically; this helper is useful for
an additional copy or explicit retrieval. Raw features are separate incremental
cache files and are not duplicated inside result.json.

Cell evaluation and headless advanced Mesh operations are implemented. The
solution viewer's threshold/evaluation panel reads saved artifacts locally;
it is separate from the server evaluation operation.
Two-endpoint link projects use the existing ordinary Mesh sequence. Verified explicit project deletion is implemented.

## Cell metrics, solve and results

Cell now provides its complete core execution path in its own namespace:

```python
project.cell.build_candidate_edges(primary_tech="lte")
tuning = project.cell.tune_sectors()  # Optional; honors antenna-profile policy.
metrics = project.cell.compute_metrics(geo_base_url="http://features-service:8080")
if metrics["valid"] and metrics["complete"]:
    solved = project.cell.solve()
    if solved["valid"]:
        saved = project.cell.save_result()
        placements = project.preview_placements()
```

Cell supports the same metric batching/supplied-cost and solver options as Graph,
with get_metrics(), get_solution(), get_result() and save_result(). These inherited
HTTP/IO methods are defined once in planners/_execution.py and dispatch through
the interface's bound kind. Cell candidate/tuning methods remain in planners/cell.py;
Graph candidate methods remain in planners/graph.py. Nothing moves onto Project.

The server uses the current Cell graph, including applied tuning. Results include
antenna_placements (the effective snapshot), plus Cell sectors, client service and
cell load reports. Effective placements and planner kind participate in result
reuse identity. get_result/save_result work without a worker after reset, while server storage exists.
The latest successful result.json is shared by the project's successive runs;
requesting another planner's result returns result_planner_mismatch. Applied
tuning clears metrics/solution readiness; a pure preview preserves it.
See the [Cell execution contract](../project-contracts/cell-execution.md).

## Profile policy and placement output

Set auto_tune=true on an antenna profile in scenario.toml to permit automatic
tuning; omission defaults to false. Two profiles may use the same model_id with
different policies. Device/interface or placement antenna_id selects the profile.
Placement values are starting values, not an implicit lock. Compilation never
runs a search automatically. Current Cell tuning adjusts azimuth only.

```python
project.cell.build_candidate_edges()
tuning = project.cell.tune_sectors()  # Applies only permitted profile changes.
if tuning["valid"]:
    placement_output = project.preview_placements()
```

tune_sectors(apply_rotation=False) previews suggestions without changing state.
Fixed profiles do not rotate; pruning remains a separate explicit option.
The applied per-interface orientation is shared by candidates, RF gain and
metric preparation. Rebuilding Cell candidates retains current orientations.

Accepted changes arrive as numbered TOML deltas under `outputs/`, starting
with `antenna_placements_001.toml`. The server applies them in numeric order.
`project.sync()` sends the complete local inventory, including deletions.
Recover failed deliveries before syncing. After editing or removing a layer,
run `project.sync()`, `project.build()` and `project.activate()`.
Activation reuses an unchanged compilation and reloads a changed build of the same project. Close the active project before switching projects. Rebuild candidates before computing new costs. Removing every layer restores the baseline.

For comparisons use `project.graph.prepare_metric_inputs(placement_level=0)`
for the baseline or pass the highest layer number to include. Omitting the
argument uses the current configuration. These previews leave the active plan intact.

`project.preview_placements()` returns merged TOML in `content` without writing it.
`project.consolidate_placements()` verifies local files, creates a unique
`backups/<id>/` directory, promotes the merged TOML to the declared project input
(or creates and declares it), removes the included layers, rebuilds and checks
the installation. The response includes `backup` and `local_path` on success.
Use the backup to undo consolidation. Keep the workspace idle during this operation.

See the [placement contract](../project-contracts/antenna-placements.toml.md).
The old SDK and `/sdk/latest` distribution
route continue to serve the old workflows; this change does not publish or
silently replace either installed package.

## Automatic output transport (migration step 2)

The common project-bound receiver handles the top-level `outputs` inventory
before returning an operation report. It streams missing/changed files, verifies
size/SHA-256 and saves them atomically. `.outputs/` contains private pending and
completion records; it is excluded from input sync and Git. Source files are
protected, including former outputs explicitly uploaded as inputs.

An `OutputDeliveryError` carries `operation_id` and the original report when
available. `project.recover_operation(operation_id)` retrieves a finished server
publication and retries delivery without rerunning planning. A failed handoff
does not authorize project deletion.

`project.build()` now publishes and automatically downloads
`compiled_scenario.json`, including its build report/input identity, before
returning valid=true. Invalid inputs return valid=false without replacing the
previous compiled file. A new build uses a new operation ID; recovery reuses the
original execution's saved report/files and never compiles again.

```python
from cisei_planning_sdk_v2 import OutputDeliveryError

try:
    report = project.build()  # No separate output sync/save call.
except OutputDeliveryError as error:
    operation_id = error.operation_id  # Retain for a later recovery attempt.
    report = project.recover_operation(operation_id)
```

Recovery may report state=running or a valid=false technical failure report if
the operation has not published outputs. Those are not successful local builds.
Graph/Cell/Mesh metric calls and Mesh repeater calls also deliver incremental raw-cache
outputs automatically. New records are saved in chunk files under
`outputs/features/`, with index.json describing the cache. No-change calls
reuse existing versions. Activation reloads the server's last published cache,
avoiding new feature requests for matching extraction keys after worker loss.
Safe records fetched before a failed operation are delivered before its
valid=false report. Neither metric completion nor Mesh execution state is
restored by raw-cache delivery alone.

See the [feature checkpoint contract](../project-contracts/feature-checkpoint.md).
Ongoing planning checkpoints now preserve exact candidates, metric costs/history,
batch progress, Cell tuning/pruning and Mesh preparation/solve/final pruning. activate()
restores the latest matching checkpoint and reports checkpoint_restored; it does
not rerun accepted planning work. get_metrics() exposes restored batch progress.
Solve saves its full result automatically, and tuning saves numbered placement changes.
See the [planning checkpoint contract](../project-contracts/planning-checkpoint.md).

Fresh-server restoration and verified explicit-close deletion are implemented. See the
[output contract](../project-contracts/operation-outputs.md).

## Restore after the server copy is gone

Opening/resuming still transfers nothing and never silently replaces a missing
server project. Explicitly create new storage, sync inputs, then restore saved
generated files from this folder's completed delivery records:

```python
project = client.open_project(folder, mode="new")
project.sync()
report = project.restore()
if report["valid"] and report["restored"]["compiled"]:
    project.activate()
status = project.status()
```

The server validates the files, rebinds project/compiled/result identities and
preserves accepted planning work without recompiling or rerunning algorithms.
Changed inputs can keep reusable features while requiring a new build; damaged
current artifacts block restoration with structured feedback. Private credentials
and local delivery databases are not uploaded. Do not manually edit generated
artifacts or delivery records.

restore(source_project_id=...) can select a prior identity explicitly. Lost
responses or local save failures use recover_operation(id). save_result preserves
the exact generated bytes when copying to an explicit path.

status() uses saved storage before a worker session exists, and checks actual
in-memory prerequisites when already connected. Each operations entry includes
ready and requires codes/messages. status(include_runtime=False) always inspects
storage. Readiness checks prerequisites, not future parameter/file validity.

See [restoration](../project-contracts/project-restoration.md) and
[status](../project-contracts/project-status.md).
[Explicit close](../project-contracts/project-close.md) deletes server storage
after verifying saved local bytes and receipts; it performs no downloads.

Advanced Mesh server routes and headless SDK methods (batches/retries and saved
link proposals) are available. Read-only HTML viewers are available through an explicit UI import; Jupyter controls remain pending. See [the operation contract](../project-contracts/mesh-operations.md).
The existing generic output-delivery and restoration mechanisms recognize the
new proposal artifacts.

## Headless Mesh continuation and redesign

Use `project.mesh` after synchronizing, validating, building and activating the
project. All planning logic and file interpretation run on the server.

```python
settings = project.mesh.search_options()
report = project.mesh.add_repeaters(max_rounds=10, retry_configs=[{"max_repeaters": 8}])
# Final artifacts have been saved locally before return. Check report["valid"].

ack = project.mesh.add_repeaters(max_rounds=1, wait=False)
report = project.mesh.wait_operation(ack["operation_id"], poll_interval=0.5, timeout=60)

parents = project.mesh.path_options(node_id="a:d0:i0")
proposal = project.mesh.propose_link("a:d0:i0", "p:d0:i0")
if proposal["valid"] and proposal["can_apply"]:
    state = project.mesh.get_proposal()  # Saves the announced proposal artifacts.
    project.mesh.apply_proposal(proposal["proposal_id"])
    # Or explicitly discard: project.mesh.discard_proposal(proposal["proposal_id"])
```

A viable proposal blocks further planning until a decision. There is no round
selection or local planning fallback. `get_operation(id)` performs one status
check and saves completed outputs; `wait_operation(id)` polls it. Both work
without starting a worker. `on_progress` receives plain running-state dictionaries.
`OperationWaitTimeout` and `OutputDeliveryError` expose `operation_id` for recovery.
A timeout stops waiting, not server execution. No notebook dependency is needed.

## Explicit HTML viewer import

```python
from cisei_planning_sdk_v2.ui import NetworkView, ProposalView

NetworkView.from_project(project.path).save_html(project.path / "views/network.html")
ProposalView.from_project(project.path).save_html(project.path / "views/proposal.html")
```

These viewers read modern local Mesh artifacts; they make no API calls.
`NetworkView(result_dict_or_json_path)` also accepts Graph/Cell result files.
`MetricsView` opens a metric report or `result.json`, and `EvaluationView`
opens an evaluation report or `evaluation.json`. These reports offer searchable,
sortable tables and can be exported to standalone HTML. SDK v2 examples use
viewers for report output and leave the JSON files available for direct inspection.
Core imports never import `ui`; UI imports never require Jupyter. Standalone
HTML supports network inspection and proposal comparison, with no history
selector or planning buttons. Recreate the view after new artifacts arrive.
See [viewer usage and boundaries](../project-contracts/local-viewers.md).
Browser/notebook acceptance remains pending; Jupyter controls belong to 5.5.

### Alternative library-based network view

```python
from cisei_planning_sdk_v2.ui import VisNetworkView

VisNetworkView(project.path / "result.json").save_html(project.path / "views/network_vis.html")
```

Topology mode spreads nodes with vis-network and reduces overlap. The page also
offers geographic mode, node/link selection, saved parent-path highlighting,
labels and searchable records. Layout changes affect presentation only.
The browser loads a pinned, integrity-checked JavaScript bundle from cdnjs;
Python needs no PyVis, NetworkX or IPython dependency. The existing SVG
`NetworkView` and `ProposalView` remain available and self-contained. See the
[viewer contract](../project-contracts/local-viewers.md) for CDN/fallback behavior.

## Converted demonstration projects

After `project.sync()`, use `project.restore(archive=path)` to upload a
server-generated initial restore archive into an empty remote project. Check
both `report['valid']` and `report['restored']`, then call `project.activate()`.
The SDK transfers opaque files; server-side validation restores compilation,
feature chunks and saved planning state without rerunning planning.
Normal subsequent restoration still uses locally delivered receipts.


## Optional Jupyter replanning control

```text
python -m pip install -e "./client_sdk_v2[jupyter]"
```

```python
from cisei_planning_sdk_v2.jupyter import LinkReplanningControl
control = LinkReplanningControl(project, geo_base_url="http://features:8080")
control
# Optional: control.change_config(max_repeaters=4, sector_poles=5)
```

Select a node and parent, Propose, inspect the link, then Apply or Discard.
The accepted network changes only on Apply. A new control restores a pending
decision. Refresh/recover does not repeat the search. HTML views remain read-only;
all planning runs through ordinary SDK/server calls. The complete saved-project
example is `examples_v2/notebooks/v2_e06_01_agu_projeto_completo.ipynb`
(or its `_panel` version).

### Cell candidate link metrics in notebooks

`PlanningClient(workspace="..", timeout=120)` accepts a per-request HTTP timeout in
seconds. The LTE 450 example uses 1900; Features and hub timeouts remain separate.

`compute_cell_metrics(project, *, geo_base_url=None, batch_size=20,
batch_offset=0, geo_timeout=120.0)` is a Jupyter orchestration helper. It calls
`project.cell.compute_metrics` repeatedly, following `batch.next_offset` until
the report is complete. Every batch delivers its outputs before the next call.
It prints progress, returns the first invalid report, and does not automatically
retry transport or delivery errors. Metric computation remains on the server.
Use `project.cell.compute_metrics` directly for one explicitly controlled batch.

`show_cell_candidates` registers the latest displayed candidate graph for its
project. Clicking a link exposes a collapsed **Metrics** section. Before costs
are supplied, this section states that metrics are unavailable.

`show_cell_metrics` now updates that graph instead of returning a standalone
metrics table. It consumes a computation or `get_metrics` report, makes no API
calls, and supports partial batches. Displayed costs are retained when redrawing
the same geometry/placements and cleared when that snapshot changes. Reports
from another project or different input identity cannot update the view.
Only the latest registered graph is updated; earlier graphs remain snapshots.
After a kernel restart, display candidates first, then retrieve/show saved metrics;
no recomputation is required. The separate `MetricsView` remains available for
explicit standalone reports. Existing exported HTML and notebook outputs must
be regenerated to include new costs.

### Solution parent and edge-quality inspection

`show_cell_solution` enables local solution controls with `edge_threshold=2.0`
by default. Parent priority follows the saved preferred/alternate parent order;
an interface lacking the requested alternative falls back to its preferred parent.
A selected interface can override that display choice. Nothing changes the saved
solution or recalculates node ranks. The edge threshold colors individual link
costs and rebuilds the bottom summary and collapsed evaluation panel immediately.
Saved ranks remain separately labeled. The panel is built locally from delivered
artifacts; it makes no `evaluate`, Features, or planning calls. Independent rank
assessment through the existing evaluation API remains available separately.

### Named feature-cache versions

For complete examples, defaults and the endpoint sequence, see the
[feature extraction guide](docs/features.md) and
[extraction/cache contract](../project-contracts/feature-extraction.md).

Metric computation accepts `feature_cache_name` on Graph, Cell and Mesh:

```python
metrics = project.cell.compute_metrics(
    geo_base_url="http://features:8080",
    feature_cache_name="full-v2",
)
```

For the default full group, omitting the name (or using `"default"`) reuses the
original cache unchanged. Terrain has a separate default identity automatically.
A new name starts a separate logical cache for the same links; returning to an
old name reuses its saved values. Names are case-sensitive, 1–64 letters, digits,
underscores, hyphens or dots, starting with a letter or digit. Use a new version
name to refresh incomplete or outdated features without deleting the old cache.
Both the persisted cache and the lower-level in-memory cache respect the name.
The name is local networking metadata and is not sent as a Features API argument.

`compute_cell_metrics(..., feature_cache_name="full-v2")` keeps the same name
through all batches. When changing names, restart at `batch_offset=0`; switching
names midway is rejected to avoid mixing metric sets. Each batch still delivers
its outputs normally. Names survive project close/reopen and checkpoint restore.

These are logical cache versions stored together in the existing
`outputs/features/index.json` and immutable chunk files. Each named record carries
its name in request options (`_cache_name`); no filesystem rename or project copy
is involved. Existing caches need no format migration. This name does not select
the extraction endpoint: full versus terrain-only extraction is a separate choice.

### Match the feature group to the metric

The metric formula determines which input features are required. Callers must
choose a group that supplies **every** feature referenced by their metric:

```python
metrics = project.cell.compute_metrics(
    feature_group="terrain_propagation",
    geo_base_url="http://features:8080",
)
```

- `feature_group="full"` is the default. It uses the existing full extraction
  sequence and original default cache.
- `feature_group="terrain_propagation"` calls the separate terrain-only endpoint,
  providing `fspl`, `dist_m` and `delta_diffra`. It automatically uses a distinct
  cache identity, without requiring a manual cache name.
- `feature_cache_name` remains an optional version override, for example to
  refresh changed geographic data. Group identity is always part of terrain
  cache keys, so even identical override names cannot mix full/terrain results.

The LTE 450 custom metric uses FSPL and delta diffraction, so terrain propagation
supplies its dependencies. A metric using vegetation, building invasions or
other descriptors requires full extraction. Selecting a smaller group does not
simplify or change the metric formula. Dependencies are not inferred from metric
expressions; do not assume missing features are zero or equivalent to computed
values. Recompute costs and solve after changing groups or metric definitions.

`compute_cell_metrics(..., feature_group="terrain_propagation")` carries the same
selection through every batch. Changing group mid-batch is rejected; restart at
`batch_offset=0`. Unknown group names are rejected. There is no fallback to full
extraction when a requested terrain endpoint is unavailable: deploy the updated
Features service first. The group is recorded in metric request/checkpoint
history. Existing caches/checkpoints without a group continue to mean full.

### Cell candidate degree

`project.cell.build_candidate_edges(degree=N)` keeps at most N nearest eligible
connected primary-tech interfaces **per unconnected client**. Compatibility,
nonzero distance, optional `limit_m` and source sector geometry are applied before
selection; ties use source interface ID. Edges remain source-sector → client.
`None` keeps all eligible links, and `0` keeps none. Non-routing unconnected clients
are destinations, never serving candidates for one another. Each client has its
own quota; clients do not compete for a sector quota. Distinct sector interfaces
on one tower count separately. No RSSI or metric has been calculated at this stage.

This corrects the previous Cell behavior that capped clients per source sector.
Rebuild candidates and recalculate costs/solve to apply the correction; saved
views are snapshots. Sector capacity/client limits are deferred. `parent_set_size`
controls parents retained by solving and is a separate setting. Graph and Cell now use the same post-construction reduction. All eligibility
rules and distance filters run first and the complete graph is formed. Degree
then selects nearest eligible serving neighbors per unconnected interface.
Non-routing leaves cannot serve as parents, and their child links do not consume
a router's parent-neighbor quota. For an undirected router-router edge, selection
by either endpoint retains the edge; degree is not a strict total incident-edge
cap. Connected roots have no client-capacity quota. Graph rules retain their
individual degree settings; an unlimited rule or preserved manual/internal edge
is not overridden by another rule's limit.


### LTE simulation panel

`examples_v2/notebooks/v2_example_2_lte_simulation_panel.ipynb` opens the same
`v2_example_2_lte_simulation` project as the exposed-cell notebook. Opening and
`await panel.load_saved_results()` restore reports without rebuilding candidates,
computing costs or solving. Existing Features caches stay in that project.

`CellPlanningPanel(project, feature_group="terrain_propagation", batch_size=20,
geo_timeout=300, degree=3, parent_set_size=2, allow_tuning=False)` configures future
button actions for this study. Settings remain editable and collapsed; changing
feature group/source marks prior costs outdated. Tuning/reset actions are omitted
when `allow_tuning=False`. Defaults for existing panel callers remain full
features, one metric request, 120 s Features timeout and tuning enabled.

The `compute_cell_metrics` helper also accepts an optional `on_batch(report)`
callback for UI progress; without it, progress is printed as before. The panel
uses it to append batch progress to its Metrics tab while SDK calls run off the
kernel event loop. All planning and physical feature extraction remain remote.

### Optional equipment replacement input authoring

The replacement-set workflow is now connected to project preparation. Use
`prepare_derived_project(source, destination, recipe=...)` with the working
`[sets.<name>] select="..."` / `[[replacement]] from_set, replace_with` TOML
example, or call `authoring.prepare_replacement_project` explicitly.
`authoring.select_network_groups` evaluates read-only SQL against an original
snapshot. `authoring.preview_replacements` reads the recipe and returns group
members and proposed assignments without creating or changing project files.
The old recipe path remains temporarily for the existing notebooks during review;
it will be removed when the example is migrated to this model.

The current source reader is `authoring.read_existing_network(source,
result=None)`. It accepts resolved configuration, a `{scenario, result}` bundle,
a JSON snapshot or a folder containing `compiled_scenario.json`. An embedded
`scenario.toml` also works. CSV-only inputs must first be compiled by the service;
the SDK does not reconstruct resolved instances from CSV. A prior CISEI solve
is not mandatory. Imported topology, ranks and metrics are optional evidence.

`network.scenario` and `network.result` return defensive copies of canonical
records. `network.tables()` exposes actual `sites[].devices[]` and
`sites[].interfaces[]` instances alongside the existing topology tables. Top-level
scenario `devices`/`interfaces` remain profile catalogs. Multiple devices per
site, arbitrary IDs and disabled interfaces are preserved.

Each named SELECT must return one column called `device_id` containing existing
equipment IDs. Duplicate rows become one membership. Queries run in declaration
order; each prior group becomes a relation of selected original device records.
They can join `sites`, `devices`, `interfaces`, `rpl_nodes`, `interface_inventory`,
`planned_nodes`, `planned_edges`, `metric_edges` and `candidate_edges`.
`devices` contains `sites[].devices[]`, not the profile catalog. Arbitrary scalar
attributes retain their names/types; structured attributes are JSON text usable
with `json_extract`. Standard optional columns exist as SQL NULL when absent.
Unknown custom columns produce explicit query feedback; `preview["schema"]`
lists available columns.

Three standard SQLite views hide common joins:

- `equipment`: original device attributes plus site `lat`/`lon` (including devices without coordinates).
- `equipment_rank`: calculated rank per interface, with `device_id`, `site_id`, `interface_id`, `tech`, `rank` and `parent_interface_id`.
- `preferred_links`: preferred child-to-parent relations with `device_id` (child), `site_id`, `interface_id`, `tech`, `parent_interface_id`, `parent_device_id` and `metric`.

For example, `SELECT DISTINCT device_id FROM preferred_links WHERE metric > 3.5`
selects equipment with a poor preferred link. Missing metrics remain NULL;
secondary/candidate edges are never substituted. Multiple interfaces remain
separate rows: filter `tech` explicitly or use `DISTINCT` as appropriate.
No device-level rank is inferred. The views are read-only and their columns also
appear in `preview["schema"]`. Named sets can reuse these views and earlier sets.
Recipes may define `[views.<name>] select = "..."` using standard SQLite SELECTs.
Unlike sets, views can expose multiple columns and do not materialize equipment
membership. For example, `strong_lte` can join equipment to calculated ranks,
and `needs_new_tech_locations` can join an earlier named set to equipment
coordinates. The final gateway set then only joins these two views and filters
`distance_m(...) <= 3000`; see `examples/replacement_sets.toml`.
Views are registered before set evaluation; any set they depend on must already
be evaluated when the view is used. Sets still run in declaration order.
All views, including unused definitions, are validated under the read-only
restrictions. Names cannot shadow source tables, standard views or sets.
View definitions and columns appear in `preview["views"]` and `preview["schema"]`.
They exist only in the in-memory selection database and are excluded from the
derived scenario. The Python API accepts `select_network_groups(..., views=...)`.

SQLite views do not take arguments; thresholds and distance conditions remain
ordinary SQL in the recipe. There is no stored-procedure or custom query language.

SQLite executes one read-only SELECT/CTE per group in memory, with restricted
functions and a bounded instruction budget. It cannot change source tables,
attach databases, run PRAGMA commands or load extensions. `distance_m(lat1,
lon1,lat2,lon2)` returns great-circle metres (NULL for missing/invalid positions).
Counting/nearest-N have no special replacement behavior. The engine binds
`:infinity` and `:has_calculated_solution`; the latter is true only for a
non-installed result carrying planning provenance. Imported unknown ranks stay
unknown, not unreachable. See the example's explicit unreachable query.

Preparation now writes resolved embedded instances, not a reconstructed node CSV.
It preserves the original configuration/topology in `source_network.json` as
selection evidence. Eligible existing links remain candidate offers, not fixed
routes; removed/incompatible interface links are reported. Old calculated RF
costs are not promoted into a fresh solve. Changed equipment takes profile
defaults; identity, coordinates and descriptive metadata survive. Supply its
mounting height when needed. Repeats use the original snapshot; identical inputs
preserve results, and explicit `reapply=True` backs up prior state.

Missing calculation excludes only conditions using it. Initial `devices.rank`
and calculated `planned_nodes.rank` remain different columns. Preferred-link
conditions explicitly join `planned_nodes.parent` to the relevant link; candidate
or secondary links are not substituted. There is no inferred equipment-rank
aggregation or `equipment_evidence` overlay. Replacement actions run in order
and consume selected equipment once, including no-op assignments to its existing
profile. All queries keep seeing the unchanged original snapshot.
The authoritative format is the [SQL replacement contract](../project-contracts/replacement-sets.md);
see the [AI-assisted design guide](docs/replacement-design.md) for reusable query patterns.

```python
from cisei_planning_sdk_v2.authoring import (
    read_existing_network, preview_replacements, prepare_derived_project,
)

network = read_existing_network(source_project)
preview = preview_replacements(network, recipe=extension_path)
# In Jupyter, inspect the selected IDs and SQL before preparing the copy:
# from cisei_planning_sdk_v2.jupyter import show_replacement_preview
# show_replacement_preview(preview)

report = prepare_derived_project(
    network, new_project_folder, recipe=extension_path,
)
```

#### Legacy recipe path, pending migration

The old offline helper applies ordered, first-match `profile`/`tags`/`rank_lte`
predicates to original CSV rows and assigns `replace_with` device profiles.
Rank predicates read the source's saved result (or explicit `result=`); they do
not assign that solved rank to the new equipment. Matched nodes use the replacement
profile's initial defaults. For hybrid planning, define gateways as unconnected
and routing-capable, with only original access nodes remaining connected roots.

The helper writes ordinary input files and a replacement/provenance report to
a new or empty destination. A directory containing only its `extension.toml` is
also accepted. It preserves the source, copies declared project-local companion
inputs, and makes no API calls or local scenario compilation. Open/sync/validate/
build/activate and the complete Graph planning sequence remain explicit afterward.
Existing derived studies are not overwritten. No topology/fixed-link mode,
connected/rank actions, copied source ranks or generated cache/result/session
copying is included. The server remains authoritative for scenario validation.

See [the replacement recipe contract](../project-contracts/extension.toml.md).
The optional authoring module is separate from core API and Jupyter imports.

### Two-phase hybrid study and cache-only transfer

The cell-based `examples_v2/notebooks/v2_example_3_lte_hybrid.ipynb` and its
`_panel` variant share `LTE_hybrid_phase1` (pure LTE) and `LTE_hybrid_phase2`
(LTE/GE Orbit Graph). Only original towers are roots. `extension_sql.toml`
selects poor preferred LTE metrics > 3.5 or calculated unreachable interfaces;
gateway candidates are LTE leaves with rank < 2.0 within 10 km of that group.
All thresholds are editable SQL, not engine policy. There is no nearest-N rule.

GE Orbit replacement field devices route and relay; RF connectivity allows
relay-to-relay links within 10 km, degree 3. Existing field devices can forward
multihop traffic without adding new sites. The internal technology key is
`ge_orbit`; 915 MHz radio/metric values remain demonstration assumptions, not
validated GE product specifications. Candidate quality and unserved equipment
must be reviewed after solving. No installed/fixed topology or copied ranks
are assumed. The replacement and live Graph workflow has been exercised;
that is not an assertion of complete coverage or engineering acceptance.

`destination.restore_features_from(source_project)` packages only completed,
hash-verified raw-cache output receipts and files from the source Project handle
and invokes the existing server restore protocol. The source may already be
closed; local receipt files and cache bytes must remain intact. No compilation,
solution, planning checkpoint, credentials or source topology are transferred.
Destination inputs must be synchronized, with no generated state yet. Cache
semantics are validated server-side; changed bytes or missing receipts stop the
transfer. Normal build and activate are still required. Matching geometry,
heights, frequency, service URL and feature group reuse those records; new
technology/frequency requests remain cache misses.

`project.restore(if_available=True, features_from=source_project)` performs that cache-only
transfer on a fresh destination before build/activate. Existing destination
state or restoration of its own saved planning checkpoint takes precedence.
It does not merge over an already-generated project cache.

`compute_graph_metrics` provides the same batch/group/timeout options as
`compute_cell_metrics` while calling Graph exclusively. `show_graph_candidates`,
`show_graph_metrics` and `show_graph_solution` present the hybrid report and saved
result, including per-link cost and parent/threshold controls. Graph candidate
reports now include server-produced interface geometry and effective placements;
viewers do not reconstruct or compile the scenario locally.

The shared vis-network viewer offers a Radio technology selector (All, LTE,
Wi-SUN or other technologies present) and an independent Internal links toggle.
Filters apply to the canvas and records table; Fit network frames the visible
interfaces. Filtering is strictly per interface: both endpoints of a visible
link must match the selected technology. Cross-technology internal links are
shown only with All technologies selected and Internal links enabled.
Isolated interfaces of the selected technology remain visible so uncovered
sites are not concealed. Solution evaluation totals still describe the complete
saved solution. Filters never change candidates, metrics or planning inputs.

Replacement preparation is explicit and can be rerun when the existing derived
inputs match. It regenerates the replacement report while preserving inputs,
sessions and planning outputs. Changed derived inputs require a new empty
destination or explicit `reapply=True`. This option preserves previous inputs
and outputs in `.outputs/replacement-backups/` and regenerates inputs for the
same project. Then reopen/sync/build/activate and regenerate planning outputs.
Review both the SQL proximity radius and radio connectivity `limit` when
changing the allowed distance; geometric selection is not RF feasibility.

Hybrid metric formulas live in project-local files, declared in the scenario and
preparation recipe as:

```toml
[files.metrics]
lte = "metrics/lte450_link_margin.toml"
ge_orbit = "metrics/ge_orbit_link_margin.toml"
```

The SDK uploads these declared dependencies unchanged. The server validates and
loads each formula; a technology cannot also have an inline `[metrics.<tech>]`
definition. Recipe metric files are copied from beside the recipe when preparing
the derived project. After editing a metric file, sync/build/activate the project
and rerun the affected planning steps.

`show_replacement_preview(preview)` displays collapsed view definitions,
set SQL, original equipment membership and ordered action counts. After preparing,
use `show_replacement_preview(report["selection_preview"])` to inspect the exact
selection used. This is the helper used by both migrated example 3 notebooks.
`show_replacement_rules` remains only for the legacy CSV recipe shape.

For phase-2-only sessions, `features_from` and `restore_features_from` also accept
an existing phase 1 folder path. Source metadata and delivery receipts are read
locally in read-only mode; phase 1 need not be opened, activated or recomputed.
In the hybrid notebook, run the imports, skip preparation if phase 2 is already
prepared, review its saved rule/count summary, then open phase 2. Preparation
also reads phase 1 directly from its saved folder, without a `phase1` variable.
Existing-input conflicts now show an actionable message rather than generic
planning-status advice. The source baseline and existing phase 2 are preserved.

Explicitly importing `cisei_planning_sdk_v2.jupyter` installs notebook feedback
immediately, including phase-2-only sessions that start with offline authoring.
Expected SDK failures show actionable messages without Python tracebacks by
default. Script callers retain ordinary exceptions; `CISEI_NOTEBOOK_DEBUG=1`
restores diagnostic tracebacks. Unrelated notebook Python errors are unaffected.


### Notebook panel modules

`cisei_planning_sdk_v2.jupyter.panels` organizes controls by planning workflow:

- `base.py`: `BasePlanningPanel` shares notebook display, safe widget rendering,
  asynchronous button scheduling and report validation.
- `cell.py`: `CellPlanningPanel` manages Cell candidates, optional antenna tuning,
  metrics, solve, inspection and output recovery.
- `hybrid.py`: `HybridPlanningPanel` manages original-network replacement preview,
  backed-up preparation, phase 2 open/resume and Graph candidates/metrics/solve.

Radio technology is input data and display configuration, not a panel subclass.
Panels call the public SDK and reuse `VisNetworkView`; they contain no planning
algorithms. Legacy `jupyter.cell_panel` imports remain supported. New notebooks
may import classes from `jupyter` or `jupyter.panels`.

`examples_v2/notebooks/v2_example_3_lte_hybrid_panel.ipynb` shares the two projects
with the cell-based example. Phase 1 opens in a normal cell; panel buttons drive
subsequent operations. Phase 2 can be opened directly from saved state without
rerunning phase 1. Preview does not apply replacements; preparation is explicit,
and replacing existing phase 2 inputs requires enabling the backup option.


### Rank layout for solved networks

The shared `VisNetworkView` offers **Rank** alongside Topology and Geographic
when the saved planned-node records contain calculated ranks. Candidate views
never offer Rank. This applies across Cell, Graph and Mesh result viewers,
independently of radio technology or notebook/panel presentation.
`VisNetworkView(result_path, layout="rank")` selects it initially; using Rank
without saved calculated ranks raises a clear error.

Vertical position is proportional to saved calculated interface rank (zero at
the top). Initial inventory rank is not substituted. Unknown/unreachable records
are placed in a separate bottom band. Horizontal placement follows preferred
parents and reserves label footprints across nearby ranks to reduce overlap;
positions are fixed in this mode. Layout and filters do not change solved data.
Alternative-parent display does not recalculate the saved ranks. Very large
rank outliers can compress the visible range: zoom and filter as needed.


### E06-01 complete network redesign

`examples_v2/notebooks/v2_e06_01_agu_projeto_completo.ipynb` preserves the AGU-S
construction, optional manual proposal, wider retry, final scoring/solve/pruning
and load-weighted evaluation phases. Both cell and panel notebooks use
`v2_e06_agu_redesign`. Inventory and trained metric
are preserved; dependencies are project-local and declared in `[files]`.

Optional Jupyter adapters `add_mesh_repeaters` and `compute_mesh_metrics` provide
progress and durable metric batches through ordinary `project.mesh` methods.
They do not define a second planning algorithm. Construction stays bounded and
user-driven; opening the notebook does not automatically plan all 32 demands.

`project.mesh.evaluate_paths(path_metric="max_load_weighted_path",
network_metric="default_network")` reuses server scoring, saves evaluation in
`result.json` and does not replan. Graph and Cell expose the same evaluation call.
`PathEvaluationView(report_or_result_path)` presents scores and summary. See the
[path evaluation contract](../project-contracts/path-evaluation.md). Parent
optimization and distinct congested-link counting remain separate operations.

### Mesh workflow panel

`MeshPlanningPanel(project)` (from `cisei_planning_sdk_v2.jupyter`) specializes
`BasePlanningPanel` for Mesh construction, link inspection/replanning and final
network evaluation. Implementation: `jupyter/panels/mesh.py`. It requires notebook
widget support. Open the project in a normal cell first; constructing the panel
or changing tabs makes no service requests.

The panel provides construction and wider-search settings, independent link
inspection, candidate generation with `preserve_existing=True`, full-feature
metric batches, solve, pruning and load-weighted path evaluation. Connections
and timeouts use the project's SDK context. The hard solve limit, construction
segment target and viewer color threshold remain separate controls. Saved-view
buttons only read existing local outputs. Other actions explicitly invoke the
ordinary SDK methods and replace their tab's output; earlier tabs are snapshots.
Recovery uses the operation ID returned by SDK errors. Apply/discard/recover a
link proposal before starting another planning action. Do not run concurrent
planning from another notebook. Close with `project.close()`
after actions finish.

Example: `examples_v2/notebooks/v2_e06_01_agu_projeto_completo_panel.ipynb`.
It shares `v2_e06_agu_redesign` with the cell-based notebook; it does not create a
second study or automatically launch construction.

The link inspection/replanning control starts with no selected pair. Choose an
entry in **Planned link** to populate Node and Parent from the saved accepted
network (preferred or secondary parent), or choose a Node and explicitly select
its Parent. Eligible parents are displayed in increasing projected distance
from that node, with preferred/secondary markers and saved rank as additional
guidance. Missing coordinates are labeled and sorted last. Changing Node clears
Parent; no parent is chosen automatically. The confirmed pair is shown above
the actions, and Inspect/Propose remain disabled until it is valid. Refresh
reloads delivered topology and eligibility without running a search. The graph
automatically highlights and frames the confirmed pair. A pair without an
accepted link is shown as a dashed, explicitly labeled selection preview; it
does not create a candidate, proposal or saved link. Show current network
reloads the delivered topology while retaining this focus. Graph click selection
is not implemented by this control.

The selected-network graph is displayed before the proposal output. Historical
unsuccessful search results are kept in a collapsed section labeled with their
own source/parent pair, so they cannot be mistaken for the current selection.
A pending applicable proposal opens its own section for review; it remains a
separate result until Apply.

Mesh panels check worker readiness when displayed, before planning actions and
after completion/recovery. This reads status and starts no planning. Until the
check completes, planning buttons are disabled. **Refresh readiness** repeats
the check; disabled buttons expose their prerequisites in tooltips and an
expandable explanation. Button rows only wrap for available screen width; they
are not workflow stages. An enabled planning action does not require repeating
previous actions, although its submitted parameters still undergo validation.
An old local `result.json` does not establish that the current restored checkpoint
is solved: construction or candidate edits may have invalidated final execution.
Saved-view buttons remain separate from server planning readiness.

### Preview preferred parent changes (Mesh)

After solving with `parent_set_size=3`, use the saved tree to compare objectives.
Each preview starts from the same saved solution. It does not commit changes,
request Features, or modify the checkpoint. The parent limit includes the
preferred parent. An empty list of changes is a valid outcome.

```python
preview = project.mesh.optimize_parents(
    path_metric="hop_count_path", network_metric="default_network"
)
if not preview["valid"]:
    raise RuntimeError(preview["issues"])
print(preview["baseline"]["network_score"], preview["optimized"]["network_score"])
print(preview["changes"])
from cisei_planning_sdk_v2.ui import VisNetworkView
VisNetworkView(preview["network"], solution_controls=True)
```

See [E06_02](../examples_v2/notebooks/v2_e06_02_agu_selecao_de_pais.ipynb)
for independent hop-count and peak-load experiments on the E06_01 project.
Use `max_load_weighted_path` with `max_path_network` for both the reference
evaluation and the parent preview to minimize the maximum weighted link load.

`PathEvaluationView(report)` accepts the response from either evaluation or
optimization. Paths shows one scored origin per row. Select its ID to inspect
the route. Links counts routes crossing each directed link and routes for
which that link has the largest load times cost. Tied maxima count on every
tied link, with the first shown in Paths. Older evaluations without these
tables retain their score list until evaluated again.

### Read-only link failure evaluation

After solving, call the same method on Graph, Mesh or Cell. For example, with
the E06 mesh solution and its retained alternate parents:

```python
from cisei_planning_sdk_v2.ui import PathEvaluationView
failure = project.mesh.paths_with_failures(
    failed_links=[("599871668:d0:i0", "AGU-S-P7-001:d0:i0")],
    path_metric="max_load_weighted_path", network_metric="max_path_network",
)
PathEvaluationView(failure)
```

The worker accepts retained interface pairs in either direction. An empty list
evaluates normal operation without saving. An unknown or unretained pair returns
a validation error. Each call starts from the saved tree, checks reachability
to connected roots and chooses the preferred surviving parent or the first
surviving saved alternate. Internal hops must also be retained. The origin uses
the surviving interface with the lowest saved rank. No ranks are recalculated.

Impact rows compare the complete original and surviving routes per attached
equipment item, or per communication device if there is no inventory. Previously
unserved endpoints are separate from new disconnections. Only surviving paths
contribute to loads and scores. With no surviving scored paths the network score
is null. This operation does not solve, contact Features or write artifacts.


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

### External access in a replacement profile

E07_02 keeps the original GE interface and adds a second interface at the
selected relay. Set `medium = "external"`, `connected = true` and `rank = 6.0`
on the public LTE interface. Frequency, transmit power and antenna are optional
for external access. Interfaces inherit device connectivity and rank when
overrides are absent. An internal connectivity rule with zero cost connects the
two interfaces. The initial rank is a routing preference, not an RF link metric.
The operator infrastructure is outside the modeled network. The 17 failure
scenarios cover GE links only and assume service at the external interface.

## Directional antenna proposals

With an active Graph project and built candidates, request a server preview
using `project.graph.tune_directional_antennas(targets, adjust_downtilt=True)`.
Review its `changes` and then call
`project.graph.apply_directional_antennas(proposal["proposal_id"])`.
The SDK downloads the numbered layer. To undo a change, remove its layer,
synchronize, rebuild and reload as described above. Recompute metrics and routes.
See the [placement contract](../project-contracts/antenna-placements.toml.md).

## Inspecting inputs before computing costs

After candidate generation, Graph, Cell and Mesh expose three independent SDK v2 calls.

```python
raw = project.graph.extract_features(batch_size=20)
prepared = project.graph.prepare_metric_inputs(batch_size=20)
for row in prepared["records"]:
    if row.get("kind") != "internal":
        print(row["src"], row["dst"], row["tx"]["ant_gain"], row["rx"]["ant_gain"])
costs = project.graph.compute_metrics(batch_size=20)
```

POST to the planner's `features/extract` or `metrics/prepare` endpoint for the
first two operations. Both accept the geography, direction and batch options
of `metrics/compute`, excluding supplied costs and static completion.
Use the same cache name, feature group and geography settings across stages.
Continue each batch with `batch_offset=report["batch"]["next_offset"]` until
`complete` is true. Without a batch size the entire remaining range is returned.

Each operation fills missing raw feature records and delivers reusable feature
checkpoints. Extraction returns geography in `records[].features`. Preparation
adds `tx` and `rx` with effective `ant_gain` in dBi for each RF endpoint.
Bidirectional requests include a nested `reverse` record. Internal links have
no antenna inputs. Neither preview marks costs ready or replaces a solution.

Prepared records are snapshots. Call preparation again after a placement change.
Computation prepares current inputs internally, so no previously returned
snapshot can inject stale gains. Orientation-only changes preserve the raw
geographic cache. Previously applied costs and routes require recomputation.
