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

## Implemented workflow

```python
from cisei_planning_sdk_v2 import PlanningClient

client = PlanningClient("http://planning-hub:8080", workspace="/path/to/workspace")
project = client.open_project(client.workspace / "projects/example", mode="new")
report = project.sync()
validation = project.validate()
if not validation["valid"]:
    print(validation["issues"])

# Later, including after worker/session timeout:
project = client.open_project(client.workspace / "projects/example", mode="resume")
```

The workspace directory must exist; its project subdirectory can be empty and
is created when opened. `Project.path` is the local folder. Server credentials
are saved privately in `.session.json`; without an explicit resume/new choice,
existing metadata raises `ProjectChoiceRequired` for a caller/UI/agent to handle.

Opening does not upload files or compile. Explicit sync transfers raw inputs
selected by scenario.toml's `[files]` list, preserving relative paths. It does
not delete server files or invoke validation/planning. See the
[storage/recovery contract](../project-contracts/project-session.md) and
[sync contract](../project-contracts/upload-manifest.md).

## Boundary

Dependencies are requests and tomlkit only. There are no imports from the old
SDK or cisei_lib, and no local profile expansion, scenario compilation, metric
evaluation or planner implementation. Future viewers should reuse presentation
source deliberately; this package does not copy the old viewer/compiler tree.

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
is marked closed. Reopen explicitly with mode="new", sync, restore and activate.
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
without deleting it. Closing a project or replacing its worker preserves saved
results. Retrieval does not restore candidates, metrics or solver objects.

save_result(path=None, parameter_hash=None) retrieves that output and atomically
writes it locally (default: project folder/result.json). It returns the retrieval
report with local_path added on success. Invalid retrieval reports do not write
a file. Solve already saves result.json automatically; this helper is useful for
an additional copy or explicit retrieval. Raw features are separate incremental
cache files and are not duplicated inside result.json.

Graph/Cell evaluation and optional Mesh planning controls remain pending. Headless advanced Mesh operations are implemented.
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
        placements = project.save_placements()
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
    placement_output = project.save_placements()
```

tune_sectors(apply_rotation=False) previews suggestions without changing state.
Fixed profiles do not rotate; pruning remains a separate explicit option.
The applied per-interface orientation is shared by candidates, RF gain and
export. Rebuilding Cell candidates retains current applied orientations.

project.export_placements() produces complete effective placement TOML on the
server. project.save_placements(path=None) also saves it locally, by default to
outputs/antenna_placements.toml, without changing input files or scenario.toml.
Both return structured reports; successful local saving adds local_path.
The server protects synchronized inputs at the output path from overwrite.
Promoting output to a later run is explicit: copy/select it as an input, keep
matching profile/interface IDs, sync and recompile. Policies remain profile-owned;
choose a fixed profile if subsequent tuning must not change the installation.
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
Solve saves its full result automatically, and tuning saves effective placements.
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
responses or local save failures use recover_operation(id). save_result and
save_placements preserve the exact generated bytes, including when copying to an
explicit path; they do not invalidate the recorded versions by reformatting JSON
or translating line endings.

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
example is `examples_v2/notebooks/v2_e06_mesh_replanning.ipynb`.
