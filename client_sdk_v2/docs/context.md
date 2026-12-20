# Shared service context

Configure SDK v2 once, before opening a project or constructing notebook controls:

```python
from cisei_planning_sdk_v2 import configure_context

configure_context(
    network_url="http://network-service:8080",
    network_timeout=14400.0,
    features_url="http://192.168.100.29:8080",
    features_timeout=300.0,
)
```

No connection is opened by configuration. Ordinary calls then omit connection
arguments:

```python
from cisei_planning_sdk_v2 import PlanningClient

client = PlanningClient(workspace="..")
project = client.open_project("../projects/v2_e06_agu_redesign")
sync = project.sync()
validation = project.validate(raise_on_error=True)
restoration = project.restore(if_available=True)
build = project.build(if_needed=True, raise_on_error=True)
activation = project.activate(raise_on_error=True)
construction = add_mesh_repeaters(project, max_rounds=1)
improvement = LinkInspectionAndReplanningControl(project)
metrics = compute_mesh_metrics(project, feature_group="full", batch_size=10)
```

Precedence is explicit argument, client context, environment/built-in defaults.
`PlanningClient(base_url=None, workspace=..., timeout=None, context=None)` captures
an immutable context when constructed. Its explicit URL/timeout override the
Networking defaults. Project methods and inspectors use that client's context,
so later changes to process defaults do not redirect an already opened study.
Reopen with a new client to adopt changed context defaults. Existing explicit
URLs/timeouts remain supported. `None` means use context for these connection
arguments. Read process defaults with `get_context()`; inspect a client's captured
defaults with `client.context`. Configuration is in memory, not a project input,
cache identity, credential store or global server environment change.

For independent clients, pass an explicit `SDKContext(...)` to `PlanningClient`
instead of changing process defaults. No notebook variable needs to be passed
through every subsequent planning or inspection call.

Defaults: Networking uses `NETWORK_SERVICE_URL` or
`http://network-service:8080`. Features uses `PLANNING_FEATURES_BASE_URL`, then
`FEATURES_SERVICE_URL`, then `GEO_BASE_URL`, then `http://features:8080`.
Both default timeouts are 120 seconds. URLs must be HTTP(S); timeouts must be
positive finite seconds. Invalid configuration leaves prior defaults intact.

`network_timeout` is the HTTP request timeout, not a deadline for an asynchronous
planning job. Mesh `timeout` on `add_repeaters`, `propose_link` or `wait_operation`
remains a separate optional waiting deadline; omission still means no waiting
deadline, and timing out does not cancel server work. `features_timeout` supplies
`geo_timeout` for metric extraction and Mesh construction/proposals and the
Features client timeout for notebook inspection. Per-call `geo_base_url` and
`geo_timeout`, or inspector `features_url` and `features_timeout`, take precedence.
The optional Mesh job `geo_timeout` request field defaults to 120 seconds for
older clients. It is transport configuration, not a Mesh search option, and does
not reset failed studies or alter path selection.

The configured Features URL must be reachable from both the Networking worker
(planning calculations) and the notebook (direct geographic inspection). A shared
LAN address such as the example above satisfies that when routing permits it.
Configuration does not change Jupyter's networking or restart either service.

## Project-owned viewer defaults

Opening a project makes it the process default for local viewers. With a single
open notebook study, use `VisNetworkView()`, `VisNetworkView.from_project()`,
`VisNetworkView.from_configuration()`, `MeshExpansionView()` or
`MeshExpansionView.from_project()`, and `PathEvaluationView()` without repeating
standard output filenames. Configuration uses `compiled_scenario.json`; Mesh
network views use `outputs/mesh_preparation.json`; Graph/Cell network views and
path evaluation use `result.json`. Planner selection reads the saved checkpoint,
never file modification times. Edge-only Mesh candidate reports use the default
project's saved geometry when `network` is omitted.

A Project object, project folder, standalone JSON file, or report dictionary
can still be supplied explicitly. For example, `VisNetworkView.from_project(other)`
inspects another project without changing the default. Use explicit projects when
working with several studies concurrently: the most recently opened project is
the process default, including opens performed by notebook panel worker threads.
Closing that project clears the default; it does not silently switch to an older
project. With no default, omitted-source calls raise an actionable error. Explicit
saved artifacts remain inspectable after close. Viewers read local files only;
they do not activate a server session, calculate anything or refresh old outputs.

## Check services before opening a project

Immediately after `configure_context(...)`, call `service_status()` for a
structured report, or `show_service_status()` from the SDK's `jupyter` module
for a notebook table. Both use context endpoints; explicit `network_url`,
`features_url`, `context`, and `timeout` remain available. Status probes run in
parallel with a short default timeout of five seconds rather than the long
planning request timeout. They call only `GET /status`, without registering
sessions, starting workers, opening projects, or changing saved state. Failures
are reported independently for each service. A reachable hub does not prove
worker registration, geographic data availability, or connectivity from the
Networking worker to Features. The check originates from the notebook/caller.

## Continuing a previously tested Mesh configuration

Reopening retains completed study history. Returning to previously used search
settings skips its exhausted sources if the accepted network is unchanged, even
after trying other settings or restoring a worker. Successful connections reset
that eligibility as before. A new configuration can run new studies. Changing
only endpoints, request timeouts or max_rounds does not reset completed failures.
An interrupted service request is not a completed failed-path study and may be
retried. View the construction summary/history to distinguish these cases.

## Opening progress and timings

Detailed output is opt-in: set `configure_context(debug=True)` before opening.
The default is `debug=False`, which keeps normal opening output concise. Failure
messages remain visible. Timings are still collected in either mode. Context
`debug` must be a boolean; service endpoints and search settings are unaffected.

In debug mode, `open_source_example(...)` and `open_saved_project(...)` print each stage before
it begins, its elapsed seconds on completion or failure, and cumulative opening
time. Long stages print a heartbeat every ten seconds. Source opening separates
workspace/client preparation, project storage resume, input synchronization,
syntax validation, saved-output availability checks, restoration (when needed),
backup/compilation (when needed), session connection, Networking worker startup,
and activation/loading. Saved-project opening also times proposal recovery and
reading the final local summary when applicable. Worker startup is measured with
the existing read-only `/projects/active` worker route before activation; this
creates no planning operation. No Features registration or calculation is added.

After successful opening, `project.opening_timings` holds stage durations and
`project.opening_elapsed_seconds` holds the total. These are local diagnostics,
not saved planning state. A stage duration includes all SDK/API work inside it
(e.g. restoration can include file hashing, packaging, transfer and verification);
it is not a server CPU measurement. Timings identify where further profiling is
needed without changing search settings or rerunning construction.

With `debug=True`, opening also prints nested server activation timings, including
cache restoration, publication lookup and Mesh reconstruction. See
[activation profiling](activation-performance.md) for interpretation and measurements.
