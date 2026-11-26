# SDK responsibility review and migration plan

Status reviewed: 2026-11-25. Core implementation evidence remains the recorded
SDK v2/server runs below; steps 5.2–5.3 implement the advanced Mesh server and headless client.
The project lifecycle and its seven artifact-delivery steps are implemented.
**The overall SDK migration remains in progress.** Completing delivery did not
migrate every planner, specialized workflow, viewer or notebook.

The [SDK UI contract](sdk-ui-contract.md), agreed 2026-11-24, governs viewer and
panel migration: explicit Jupyter imports, local artifact visualization/authoring,
optional public-API controls, and complete workflows without the UI.

The actionable backlog is maintained in the
[module inventory and TODO list](network-service-module-inventory.md#sdk-migration-todo-2026-11-23).
The [artifact audit](sdk-v2-artifact-delivery-audit.md) preserves the earlier
findings and implementation history; it is not the current migration checklist.

## Current migration status

| Area | Implemented in SDK v2 | Remaining migration |
| --- | --- | --- |
| Project lifecycle | Open/create/resume, explicit input sync, syntax validation, build, activation, status, restoration and explicit close; one active project per user worker | Running-reservation reconciliation and other recovery hardening listed in the TODO |
| Artifact delivery | Immutable operation outputs, automatic verified local saves, incremental raw-feature checkpoints, ongoing planning checkpoints and new-server restoration | Generic recovery of a still-current historical file without rolling back newer checkpoints; garbage collection policy |
| Graph | Static candidates, metrics/batches, solve, solution inspection and saved-result retrieval/copy | Evaluation, parent/network analysis wrappers and viewers; notebook acceptance |
| Cell | Candidates, sector tuning under profile policy, metrics/batches, solve, solution/results and effective placement output | Evaluation/viewers and notebook acceptance; general omni/directional tuning remains separate unfinished functionality |
| Mesh network | Background batches/retries, progress/polling, proposals with apply/discard, candidates, metrics/batches, solve, results and pruning; ongoing state delivery/restoration | Broader source-to-result/batch examples; manual replanning accepted by the user on e06 (2026-11-25) |
| Two-endpoint link project | Ordinary Mesh configuration with one fixed and one floating endpoint; step 4 concluded by design | No separate link-project API to migrate; verify the case in step 6 acceptance. Manual redesign proposals are part of step 5, not a separate planner. |
| Specialized workflows | Original workflows preserved; modern single-node Mesh replanning is implemented and user-validated | Extension, installed topology/diagnosis, reconfiguration, separate legacy bulk link-replanning workflows and baseline |
| Presentation | Primary vis-network viewer, attached-device/link details and separately imported Jupyter manual replanning control; older viewers retained in SDK | Other specialized viewers/controls, driven by server outputs |
| Examples/distribution | Original examples preserved; prepared v2 e06 example and manual replanning accepted by user | Broader Graph/Cell/Mesh examples and v2 distribution/package checks before switching users |

Graph is a static planner in its own right, not a preparation stage for Cell or
Mesh. Each planner retains its own workflow. SDK v2 exposes sibling interfaces
`project.graph`, `project.cell` and `project.mesh`; repeater operations belong to
Mesh. The interfaces share one active project and one current candidate graph.
Mesh executes through its own namespace over its expanded scenario; it does not
require callers to switch to the public Graph interface.

## Completed artifact-delivery work

These seven steps describe the delivery/lifecycle foundation only. They are
separate from the remaining planner migration sequence below.

| Delivery step | Status and resulting behavior |
| --- | --- |
| D1. Output contract | Complete: operation-scoped inventories, workspace-relative/project-relative paths, hashes, immutable versions and explicit dependencies |
| D2. Common transfer and recovery | Complete: authenticated downloads, durable execution/publication records, automatic SDK streaming verification and atomic local saves |
| D3. Compilation integration | Complete: server build reserves its operation ID, holds the input lock through publication and delivers `compiled_scenario.json`; recovery does not compile again |
| D4. Incremental features | Complete for current v2 producers: raw cache chunks/index persist at operation or batch boundaries; unchanged local versions are not downloaded again |
| D5. Ongoing checkpoints | Complete for current exposed stages: candidates, partial/complete metrics, effective Cell tuning/pruning, Mesh preparation/metrics/solve/pruning and Graph/Cell solutions restore without repeating algorithms |
| D6. New-server restoration and status | Complete: explicit input sync followed by opaque saved-artifact upload, server validation and identity/hash rebinding; status separates saved files from active prerequisites |
| D7. Explicit-close deletion | Complete: verify local bytes and receipts, acknowledge the current inventory, release resources and delete the server project; cleanup/lost-response retries are authenticated |

Completion is bounded by exposed SDK v2 operations. D5 does not promise
checkpointing for unexposed Mesh rounds, arbitrary in-flight instructions or
specialized workflows still running through the original SDK.

Contracts: [outputs](../../../project-contracts/operation-outputs.md),
[features](../../../project-contracts/feature-checkpoint.md),
[planning checkpoints](../../../project-contracts/planning-checkpoint.md),
[restoration](../../../project-contracts/project-restoration.md),
[status](../../../project-contracts/project-status.md) and
[close](../../../project-contracts/project-close.md).

## Next implementation sequence

For the six-part Mesh increment: steps 1–3 (execution, pruning and complete
outputs/checkpoints) are implemented. Step 4 is concluded without another
link-project API: use ordinary Mesh. Step 5 is advanced rounds/progress/path
improvement; 5.1 is specified and 5.2 server integration is implemented. Step 5.3, the headless SDK, is implemented; 5.4 local viewers are implemented; visual acceptance and 5.5 controls remain pending. Step 6 is
complete example/notebook acceptance. These are distinct from the broader SDK migration areas.

1. **Mesh network execution: implemented for core stages (steps 1–3/6).**
   Metrics, solve, result retrieval/copy and final pruning now run under
   `project.mesh`, with shared output delivery and complete ongoing/solved/pruned
   checkpoints. The server owns direction/threshold defaults. Step 6/6 example
   and notebook acceptance remains pending. Advanced headless Mesh operations are
   implemented in 5.2–5.3; optional UI migration remains pending.
2. **Step 4 concluded; server 5.2 and headless SDK 5.3 implemented.** A link project is
   ordinary Mesh with one fixed and one floating endpoint. Do not add a separate
   SDK link-project API. Step 5.1 now defines latest-state batches/retries,
   separately saved redesign proposals, apply/discard blocking and automatic
   output delivery in [advanced Mesh operations](../../../project-contracts/mesh-operations.md).
   Server guarantees and headless SDK methods are implemented. Next add optional
   UI tools as the substeps below specify.
3. **Migrate evaluation and presentation.** Add missing Graph/Cell analysis calls
   and reuse compatible viewers. Rendering stays local; topology derivation,
   semantic validation and other domain processing belong to the service.
4. **Migrate specialized workflows.** Review server ownership before implementing
   extension, installed topology/diagnosis, reconfiguration, link replanning and
   baseline. The original-SDK inventory below identifies candidates, not settled
   new classes or API names.
5. **Complete acceptance and distribution.** Run representative SDK v2 notebooks
   as each workflow becomes ready, including e06 from source through complete
   Mesh network planning. Verify isolated wheel installation and workspace
   distribution before changing default imports or retiring legacy code.

Focused regression and file-delivery/reopening checks accompany each stage.
Existing example result files do not establish that SDK v2 can skip stages.
Legacy capabilities may already have backend algorithms: pending migration does
not automatically mean a new algorithm is required.

## Step 5 decomposition and status (2026-11-24)

| Substep | Status | Scope |
| --- | --- | --- |
| 5.1 — Contracts | Defined; server implementation available | [Advanced Mesh operations](../../../project-contracts/mesh-operations.md): SDK/HTTP names, parameters/retry plans, latest-state batch boundaries, separate proposal artifacts and apply/discard behavior |
| 5.2 — Server operations | Implemented | Project-bound background jobs/progress, latest-state/retry continuation, durable pending-proposal barriers, atomic application/discard and recovery/restoration |
| 5.3 — Headless SDK | Implemented | Public methods, polling/callbacks and existing output_delivery integration; no Jupyter dependency |
| 5.4 — Local viewers | Implemented; visual/notebook acceptance pending | Latest-network/proposal artifact visualization; no historical-round selector |
| 5.5 — Jupyter controls | Pending | Separate imports, expansion/automatic retry controls, redesign decisions and change_config() without rebuilding UI |
| 5.6 — Integration | Pending | Equivalent direct API/SDK and UI workflows, pending-decision blocking, failures, automatic delivery and reopening |

User decisions: operate only on the latest accepted network; inspect the final
completed state of a batch. A viable proposal is saved separately and blocks
further changes until applied/discarded. Apply inserts the computed link rather
than rerunning its search. Proposal identity is not a round selector. UI state
holds future request settings only; no UI-only network baseline reconstruction.
Run one round per call to debug instead of exposing history navigation.

The contract names planned interfaces explicitly. Legacy routes already perform
bounded expansion and path search, but that does not make the SDK v2 project
persistence/job/decision guarantees implemented. Broader example/notebook
acceptance remains step 6/6; the original SDK is preserved.

## Current code ownership

| Location | Responsibility |
| --- | --- |
| SDK `client.py` | HTTP/authentication and project opening facade |
| SDK `project.py` | Public Project interface, local identity/session metadata and planner access |
| SDK `project_lifecycle.py` | Consolidated local file operations for sync, restore and close; the three separate helper files were removed |
| SDK `output_delivery.py`, `artifacts.py` | Generic receipts/downloads, hash verification and atomic artifact IO |
| SDK `planners/graph.py`, `cell.py`, `mesh.py` | Peer planner interfaces directly inheriting `PlanningOperations`; `common.py` holds shared transport/candidate plumbing and execution functions explicitly bound by Graph/Cell/Mesh, without a second inheritance tier |
| Server `app/routes_projects.py`, `routes_project_runtime.py`, `routes_project_results.py` | Storage/build/restore/status/download routes, worker activation/close and saved-result retrieval |
| Server `app/project_runtime/` | Planner adapters, shared execution/delivery guards and checkpoint/cache orchestration |
| Server `cisei_lib/project_io/` and planners | Input interpretation, validation, compilation, persistence and existing domain algorithms |

SDK v2 remains IO/API/presentation code. It does not build bundles, validate the
project domain locally or duplicate planners. Reading `[files]` for transfer
selection and verifying paths/hashes are IO responsibilities. Do not add small
modules merely for individual lifecycle steps; keep related helpers together.

Graph/Cell/Mesh results carry input, compilation and effective-parameter identities.
Exact retries reuse saved results. After unchanged metrics are recomputed,
cached solve rehydrates its saved solution graph before publishing a solved
checkpoint. Activation/restoration also reconstruct accepted state without RF,
tuning, repeater search or solving. Source changes require recompilation;
changed identities prevent stale result/state reuse. Result history beyond the
existing immutable operation artifacts remains a separate review item.

## Validation evidence and limits

Recorded runs in the existing Python 3.12 development container:

- Full delivery/lifecycle regression run: 165 passed.
- Final close/status/receipt changes: 80 focused tests passed.
- Consolidation into `project_lifecycle.py`: 82 storage, restoration, close and
  real HTTP tests passed.
- Peer planner hierarchy and `planners/common.py` consolidation: 166 lifecycle,
  Graph/Cell/Mesh preparation, checkpoint and real HTTP regression tests passed.
- Mesh execution/pruning integration and server-owned defaults: 192 tests passed,
  including existing Mesh domain tests and the project lifecycle suite. Seven
  existing TestClient deprecation warnings were reported. No notebook was run.

These are overlapping runs, not additive test counts. The existing TestClient
deprecation warning remains. Coverage includes Graph/Cell execution, completed
Mesh preparation/candidates, partial metric continuation, raw-cache persistence,
new identity restoration, damaged artifacts, local save failure, interrupted
installation, changed inputs/compilation, explicit deletion and lost replies.
Those recorded earlier runs do not establish migrated specialized workflows,
v2 notebook acceptance or a deployed-service acceptance run. No new tests were
run merely to update this document.

## SDK generation boundary (2026-11-18)

User decision: preserve the original SDK source and develop an independent second
SDK rather than mixing old/new opening behavior. client_sdk/ continues to provide
cisei-planning-sdk / cisei_planning_sdk. client_sdk_v2/ provides
cisei-planning-sdk-v2 / cisei_planning_sdk_v2, initially version 0.1.0.

The new client uses open_project() for storage/recovery and Project.sync() for
explicit transfers. New storage/sync source was moved out of the legacy package;
legacy client.py and exports were restored to their pre-migration versions. The
new package has requests/tomlkit dependencies only, with no legacy SDK/backend
imports or inherited compiler. Its version metadata comes from version.py.

The module/method inventory below remains a legacy SDK review snapshot. It guides
which service capabilities and presentation code to reuse; it is no longer a
plan to replace the old SDK in place. Existing notebook imports and /sdk/latest
remain on the preserved SDK. New server-managed operations will be added to v2.

## Agreed terminology and lifecycle clarification

Use **compiled scenario** for expanded, resolved project inputs, and
`build_scenario()` for the server operation that creates them. Its artifact is
`compiled_scenario.json`. Input validation is a separate lifecycle operation,
`validate_inputs()`, checking files without instantiating the project. The
server now exposes a separate `validate_inputs()` operation for declarations,
paths, file presence, TOML parsing and CSV shape. Full domain field/type/value
coverage remains incomplete. Building reruns this shared pass before construction.

Opening creates/attaches a project even when its input files are incomplete.
The intended sequence is open/create → sync → validate inputs → build scenario
→ plan. Each validation/construction stage returns its own structured feedback.
Failed builds preserve the previous successful compiled scenario. Loading a compiled scenario restores its saved instances/settings without
rereading source inputs or reapplying placements. Source edits require a fresh
build from source files and reload; legacy expanded-TOML reimport is a separate
compatibility concern.

Legacy load_scenario_bundle/load_poles_bundle and local expansion remain in the
preserved SDK. They are not copied into v2; project interpretation belongs to
the service. Viewer reuse remains a separate presentation task.

Successful server-local builds now retain a build_report with error/warning
severity in the compiled artifact; callers may request it using return_report=True.
Warnings permit complete construction, while errors block publication and preserve
the previous successful artifact. SDK v2 returns the structured reports, including warnings on successful
requests; callers must present those warnings. Coordinate mismatch warnings do not change supplied data.

## Original SDK baseline findings (2026-11-17)

The 2026-11-17 SDK snapshot had 32 Python source modules including its package initializer. The initial storage experiment used remote_project.py and PlanningClient.open_remote_project(); the active replacement is the independent SDK v2 lifecycle described above. Its public surface is broader than the package-root exports: notebooks also import module functions and classes directly. The method inventory below includes those candidates for compatibility review, not a promise to preserve every helper forever.

In the preserved original SDK, project compilation remains local. `PlanningClient.open_project()` calls `define_scenario()` → `_scenario_json()` → `local_io.load_scenario_bundle()`. That loader expands node CSV rows, applies overrides and placements, and sends an expanded dictionary to `POST /planning/scenarios/define`. Opening also parses and imports the complete local feature cache. SDK v2 uses the server builder; this paragraph describes only the preserved original SDK loading path.

Most Graph/Cell planning stages already execute through `ScenarioSession` API wrappers. The larger remaining migrations are extension preparation, installed topology construction and diagnosis, reconfiguration impact, link-replanning preparation, and baseline model training/evaluation. Moving the initial loader alone will not make this a thin SDK.

Keep local path resolution, file selection, byte transfer, atomic local saves, authentication, polling, progress callbacks, and rendering in the SDK. Keep project interpretation, validation, transformations, derived network facts, and planning on the service. Local filesystem safety and checks that an artifact can be rendered remain legitimate SDK checks; they do not duplicate project validation.

## Original SDK module migration inventory

| Original SDK modules | Original responsibility | Migration target and prerequisite |
| --- | --- | --- |
| `client.py` | Registration, workspace selection, expanded scenario definition, project opening, HTTP error handling | Retain facade and transport; replace local compiler calls after staged-project lifecycle exists. Preserve dictionary-based definition separately for compatibility. |
| `session.py` | Stage wrappers, configuration parsing, mesh input preparation, cache merge/export, viewer entry points, result saving | Retain public facade; delegate file interpretation and mesh/checkpoint decisions to service. Download artifacts and render locally. |
| `project.py` | Local paths and persistence; solution-to-project transformation; dependency-based selection | Keep local file operations. Move solution promotion and semantic selection validation to service; return input artifacts for the next project. |
| `workspace.py` | Download and extract sample workspace | Keep. Root `examples/` remains the distribution source. |
| `local_io.py` | JSON/TOML persistence, antenna-library loading, metric parsing, CSV expansion, pole expansion, overrides | Keep artifact readers/writers and generic serialization. Move project, library and metric interpretation to server. Public bundle helper needs a deliberate compatibility decision because it currently works offline without a client. |
| `antenna_placements.py`, `attachments.py` | Shared placement adapter; local equipment loading and validation | Remove from active SDK opening after server migration. Retire packaged `_placements`/`_equipment` only after all callers migrate. |
| `extended_project.py` | Merge extension configuration, apply replacement rules/ranks, preserve source identities and feature data, write a derived project | Service transformation with downloaded inputs/report. Retain `ExtendedPlanningProject.prepare` facade if a connection can be supplied compatibly. |
| `installed_project.py` | Construct installed topology, extract/enrich features, inspect links, diagnose and reconfigure | Split local presentation/persistence from service construction, enrichment and analysis. |
| `installed_diagnosis.py` | Evaluate installed links using baseline model; diagnose selected paths; configuration identity | Service domain processing. Download diagnosis reports for offline viewers. |
| `topology.py`, `dependencies.py` | Derive installed edges and descendant relationships | Service result enrichment. Viewers consume saved relationships; do not silently lose offline dependency viewing. |
| `reconfiguration.py` | Validate saved selections, calculate removal impact, reject stale/tampered confirmation; discover Jupyter destinations | Move semantic preview/confirmation to service. Keep Jupyter destination discovery local. |
| `link_replanning.py` | Read recipes, remove links/devices, select poles spatially, orchestrate searches, compose final topology and artifacts | Service workflow under mesh/replanning responsibilities, using existing mesh planner rather than a new algorithm. SDK retains calls, progress and viewers. |
| `baseline.py`, `baseline_features.py`, `rssi_model.py` | Associate measurements, filter observations, fit/evaluate expression models, generate metrics | Service baseline/model workflow. Destination in active library architecture needs review; a legacy RF implementation is not automatically a migration target. |
| `baseline_inspection.py`, `link_browser.py` | Adapt link endpoints/configuration for direct features calls, select links, manage browser state | Keep navigation. Move semantic endpoint/height/technology resolution to planning service; preserve features viewer integration explicitly. |
| `mesh_progress.py` | Submit work and poll progress/expansion operations | Keep transport/progress; server owns durable run/checkpoint identity. |
| `mesh_artifacts.py` | Split/compact mesh reports and read/write referenced study artifacts | Keep file access. Service should define artifact layout and checkpoint references; SDK should not reconstruct executable state from rendered reports. |
| `baseline_view.py`, `evaluation_view.py`, `link_panel.py`, `mesh_iterations_view.py`, `mesh_path_panel.py`, `mesh_studies_view.py`, `metrics_view.py`, `network_view.py`, `reconfiguration_view.py`, `visualization.py` | HTML/widgets/plots and interactive actions | Keep presentation. Audit imported dependency/diagnosis/feature computations and replace them with server-produced fields. Live actions call SDK operations; saved viewers read artifacts. |
| `__init__.py` | Public exports and version | Preserve exports initially. Resolve version mismatch with package metadata during packaging work, independently of migration. |

## Original SDK dependency map

Baseline chains in the preserved original SDK, not the current v2 dependency graph:

- `PlanningClient` → `PlanningProject`, `ScenarioSession`, `workspace`, `local_io` → local CSV/profile expansion and shared placement code.
- `ScenarioSession` → `PlanningClient._request` → existing planning API. It also calls `local_io` for libraries/metrics/poles, `mesh_progress` for polling, `mesh_artifacts` and project persistence for saving, and viewer modules for rendering.
- `ExtendedPlanningProject` → `PlanningProject` + `local_io` + replacement/rank processing.
- `InstalledNetworkProject` → `local_io`, `topology`, `baseline_features`, `installed_diagnosis`, `reconfiguration` and viewers.
- `LinkReplanningProject` → source project + reconfiguration + local pole selection → scenario sessions/mesh link API → local final-result composition.
- `BaselineProject` → `baseline_features` → `rssi_model` (NumPy for fitting) → model/metric/reports → baseline viewers.
- Viewers → artifacts, plus some domain helpers and direct features integration. This is the boundary to untangle before moving viewer files mechanically.

Baseline overlap: original SDK profile expansion/overrides and server `PlanningScenario`; staged builder and SDK file interpretation; shared placement/equipment source packaged in both distributions. Similar model code exists under `cisei_lib/legacy/core/rf/rssi_core.py`; equivalence is unverified. Installed/dependency/reconfiguration methods were not found as corresponding active service operations in this review. Treat these as missing service capabilities, not already migrated code.

## Original SDK entry-point compatibility inventory

| Existing entry points | Keep in SDK | Processing to move / server prerequisite |
| --- | --- | --- |
| `PlanningClient.connect`, `init_workspace`, `antenna_path`, `metric_path` | Authentication, workspace setup and local path selection | None beyond existing endpoints. |
| `open_project`, path form of `define_scenario` | File access, transfer, returned handle | SDK v2 file lifecycle is implemented: sync, validate, build, activate. Original dictionary/offline entry points remain compatibility decisions. |
| Dictionary form of `define_scenario` | JSON request adapter | Keep existing programmatic compatibility path until policy is reviewed. |
| `ScenarioSession.upload_configuration` | Select local files and send requested updates | Parse antenna libraries/metrics and validate references server-side. Determine revision/invalidation behavior. |
| `build_candidate_edges`, `compute_metrics`, `set_edge_metrics`, `solve`, `evaluate`, `evaluate_paths`, `network_metric`, `optimize_parents`, getters/exports | Existing API wrappers and returned state | Already service-backed; preserve stage ordering and output semantics. |
| `add_repeaters`, `plan_mesh_network`, `plan_mesh_link`, `load_mesh_expansion`, `remove_unused_repeaters` | API calls, progress and artifact saves | Read staged poles and mesh settings; server-owned checkpoints. Preserve explicit in-memory poles as compatibility input until reviewed. |
| `import_feature_cache`, `export_feature_cache`, `save_feature_cache` | Generic artifact transfer and saving | Current v2 producers already use server-owned chunk/index persistence and restoration; legacy cache import/export helpers remain compatibility work, not a missing v2 persistence mechanism. |
| `PlanningProject.import_solution`, `save_redundancy_selection` | Copy/download files and persist user choices | Produce next-stage inputs and validate selected topology/identity server-side. |
| `ExtendedPlanningProject.prepare` | Facade, destination selection, artifact download | Extension transformation and validation service operation. |
| Installed `import_topology`, `enrich_features`, `path_to_backbone`, `evaluate_links`, `diagnose_path`, preview/load reconfiguration | Facades, downloaded results and local selections | Installed topology/measurement/diagnosis/reconfiguration operations. |
| `LinkReplanningProject.prepare`, `replan_links` | Facades and progress callbacks | Service orchestration, pole selection, final topology composition. |
| `BaselineProject.enrich_features`, `train`, `evaluate`, `export_metric` | Facades and artifact saves | Baseline service workflow; current signatures have no client, so connection binding needs agreement. |
| `show_*`, `review_reconfiguration`, browser selection | HTML/widgets/navigation and local saves | Consume saved reports; live preview/inspection uses service calls. |
| `load_result`, `save_result`, `save_scenario`, project path properties | Generic artifact IO | Retain. Saving a supplied dictionary is distinct from compiling a project. |
| `load_scenario_bundle`, `load_poles_bundle`, direct `ExpressionModel` APIs | Compatibility decision required | Their offline return values cannot be preserved by silently replacing them with HTTP calls without a connection. |

## Current project lifecycle

1. `open_project()` creates/resumes isolated server storage without transferring
   files or constructing a planner. `.session.json` beside `scenario.toml`
   retains the project identity and recovery credential. A failed resume never
   creates replacement storage silently.
2. `project.sync()` explicitly adds/updates raw inputs selected from `[files]`,
   preserving workspace-relative structure. It does not delete unmentioned
   server files or trigger validation, compilation or planning.
3. `project.validate()` reports syntax/file inconsistencies without changing
   compiled state. `project.build()` reruns shared validation, constructs the
   compiled scenario on the server, and saves its published artifact locally.
   Blocking errors preserve the previous successful artifact; warnings permit
   construction and remain in the returned report.
4. `project.activate()` is a separate implemented operation. It loads the saved
   compilation and matching checkpoints/cache into the user worker. It does not
   reread source placements or repeat accepted planning. Another active project
   must be closed explicitly before switching projects.
5. Planner calls save server outputs and return immutable inventories. SDK v2
   automatically verifies/saves generated files before returning successfully.
   Results/features/checkpoints are separate from input sync. Validation or an
   unchanged sync does not create a new planning result.
6. `project.close()` downloads nothing. It verifies saved inputs, artifacts and
   completed receipts, acknowledges the current inventory, releases resources
   and deletes the server directory. Incomplete delivery, unfinished operations
   or changed inventories block deletion. Retry handles resource/deletion
   failures and lost replies. Minimal private deletion receipts remain for
   authenticated retries; their garbage collection is not implemented.
7. Timeout/reset/disconnection retains server storage for resume and activation.
   Explicit close marks the local session closed; reopen with `mode="new"`,
   sync inputs, restore locally saved outputs and activate. Restore validates
   and rebinds identities on the server. Stale inputs skip incompatible state
   with warnings; damaged current required artifacts block restoration.
8. `project.status()` distinguishes disk state from worker prerequisites. It
   reports ready/blocked operations; it does not promise future parameters,
   external services or validation will succeed.

Opening with saved metadata requires an explicit choice; the SDK never calls
`input()`. A closed session offers only `mode="new"`. New identities preserve
previous recovery records and completed output inventories for restoration.
The [TODO list](network-service-module-inventory.md#sdk-migration-todo-2026-11-23)
tracks remaining hardening and legacy compatibility work separately from this
implemented flow.

## Acceptance gates for remaining migration

| Gate | Current status | Evidence needed for remaining work |
| --- | --- | --- |
| Lifecycle/artifact foundation | Implemented and regression-tested | Reuse failure, source protection, identity and reopening cases for each newly migrated producer |
| Mesh network/link execution | Core network execution/pruning integrated; two-endpoint case uses ordinary Mesh | Full source-to-result example/notebook network/link runs; retain regression coverage for exact outputs, failures and restoration |
| Evaluation and viewers | Core network viewer/manual Mesh controls implemented; evaluation and specialized views pending | Analysis agrees with saved topology; offline viewers consume reports without hidden local domain calculations |
| Installed topology, dependencies, reconfiguration and promotion | Pending in SDK v2 | Stable IDs/edges, protected equipment, unchanged source files and stale/tampered selection rejection |
| Extension and link-replanning transformations | Pending in SDK v2 | Replacement rules/ranks, corridor/pole choices, final topology and provenance match controlled fixtures |
| Baseline training and diagnosis | Pending in SDK v2; destination needs review | Same observation association, fitted coefficients within tolerance, metrics and diagnosis reports |
| Notebook/package/distribution acceptance | Pending beyond focused API/SDK evidence | Isolated SDK v2 wheel installation, workspace examples and representative distributed notebooks; preserve original SDK compatibility until reviewed |


Existing tests to reuse: `test_project_io.py`, `test_scenario_configuration.py`, `test_antenna_placements.py`, `test_project_features.py`, `test_mesh_link_planner.py`, `test_mesh_network_planner.py`, `test_mesh_progress.py`, `test_sdk_installed_project.py`, `test_sdk_dependencies.py`, `test_sdk_reconfiguration.py`, `test_sdk_link_replanning.py`, `test_extended_project.py`, `test_sdk_baseline.py`, `test_sdk_baseline_features.py`, SDK viewer tests, `test_distributed_notebooks.py`, and workspace distribution tests.

The implemented lifecycle already has transfer/failure/recovery, identity, source-protection and close/reopening regressions listed above. Remaining gates are complete Mesh example/notebook acceptance, two-endpoint acceptance and advanced-round boundaries, each specialized workflow, v2 notebook acceptance and isolated package/distribution checks. Reuse the existing lifecycle fault cases for every new producer. Use controlled features for deterministic regression and a separate deployed-service acceptance run; passing legacy tests alone does not establish v2 compatibility.

Original SDK packaging findings recorded in the baseline: `pyproject.toml` declared 0.1.84 while package `__version__` was 0.1.68. At that snapshot, mandatory dependencies included requests, tomlkit, PyYAML and cisei-features-sdk. NumPy is optional for baseline and notebook use. Do not remove parsers/numerical dependencies until migrated callers and remaining serialization/viewer needs have been audited.

## Method and dependency appendix

Historical inventory generated by Python AST from the original SDK source at the review baseline. This appendix is not the SDK v2 implementation inventory. Includes public functions, explicit public methods/properties, and constructors; inherited methods are listed at their defining class. Direct private helpers/imports are recorded as supporting evidence. Calls are syntactic, not a complete runtime call graph. Notebook hits are exact method/function-name tokens in code cells under `examples/notebooks`; a hit does not establish receiver type, and no hit does not establish that an API is unused. HTTP expressions are direct `_request` calls, not a proposed endpoint list. File IO can be indirect through helpers and project properties.

### __init__.py

SDK/library imports: `cisei_planning_sdk.baseline`, `cisei_planning_sdk.client`, `cisei_planning_sdk.extended_project`, `cisei_planning_sdk.installed_project`, `cisei_planning_sdk.link_replanning`, `cisei_planning_sdk.local_io`, `cisei_planning_sdk.project`, `cisei_planning_sdk.session`, `cisei_planning_sdk.visualization`, `cisei_planning_sdk.workspace`.

No explicitly declared public functions/methods; inspect reexports and module imports.

### antenna_placements.py

SDK/library imports: `_placements`, `cisei_lib.project_io.placements`.

No explicitly declared public functions/methods; inspect reexports and module imports.

### attachments.py

SDK/library imports: `_equipment`, `cisei_lib.project_io.equipment`, `local_io`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `load_attached_equipment` (16) | — | `load_scenario_bundle`, `scenario_path.read_text` | — |

### baseline.py

SDK/library imports: `baseline_features`, `baseline_inspection`, `baseline_view`, `rssi_model`.

Private supporting functions/methods: `_save`, `BaselineProject._file`, `BaselineProject._records`, `BaselineProject._check_result`, `BaselineProject._show`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `BaselineProject.__init__` (39) | — | `(self.path / 'baseline.json').read_text`, `json.loads`, `self._file`, `self.path.is_relative_to`, `self.recipe.get` | — |
| `BaselineProject.enrich_features` (80) | — | `json.loads`, `self._file`, `self._file(measurements).read_text`, `self.enriched_features_path.exists`, `self.enriched_features_path.read_text`, `self.features_path.read_text`, `self.measurements_path.read_text` | e08_baseline_tecnologia.ipynb, e09_diagnostico_bro.ipynb, e13_diagnostico.ipynb |
| `BaselineProject.train` (114) | — | `evaluate_model`, `fit_expression_model`, `json.loads`, `self._records`, `self.data_path.read_bytes`, `self.enriched_features_path.read_text`, `self.model_path.read_bytes`, `self.recipe.get` | e08_baseline_tecnologia.ipynb |
| `BaselineProject.evaluate` (155) | — | `ExpressionModel.load`, `evaluate_model`, `self._records`, `self.data_path.read_bytes`, `self.model_path.read_bytes` | custom_configuration.ipynb, e08_baseline_tecnologia.ipynb, example1_LTE_planning_basic.ipynb, graph_planning.ipynb, custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `BaselineProject.export_metric` (185) | — | `ExpressionModel.load`, `self.metric_path.parent.mkdir`, `self.metric_path.write_text`, `tomlkit.dumps` | e08_baseline_tecnologia.ipynb |
| `BaselineProject.show_training` (216) | — | `self._show` | e08_baseline_tecnologia.ipynb |
| `BaselineProject.show_evaluation` (220) | — | `self._show` | e08_baseline_tecnologia.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb |
| `BaselineProject.inspect_divergent_links` (224) | — | `(self.path / 'evaluation.json').read_text`, `json.loads`, `self._check_result`, `self._records` | e08_baseline_tecnologia.ipynb |

### baseline_features.py

Private supporting functions/methods: `_number`, `_text`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `request_key` (24) | — | `json.dumps` | — |
| `observation` (61) | — | `json.dumps` | — |
| `validate_cache` (94) | — | `json.dumps` | — |
| `enrich_cache` (122) | — | — | — |
| `training_records` (174) | — | — | — |

### baseline_inspection.py

SDK/library imports: `link_panel`.

Private supporting functions/methods: `BaselineInspectionPanel._label`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `finite` (8) | — | — | — |
| `MeasuredLinkScenario.__init__` (16) | — | — | — |
| `MeasuredLinkScenario.link` (21) | — | — | — |
| `BaselineInspectionPanel.__init__` (48) | — | — | — |

### baseline_view.py

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `training_view` (7) | — | — | — |
| `evaluation_view` (25) | — | `json.dumps` | — |

### client.py

SDK/library imports: `cisei_planning_sdk.local_io`, `cisei_planning_sdk.project`, `cisei_planning_sdk.session`, `cisei_planning_sdk.workspace`.

Private supporting functions/methods: `PlanningClient._library_path`, `PlanningClient._scenario_json`, `PlanningClient._request`, `PlanningClient._url`, `_json_value`, `_find_workspace`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `PlanningClient.__init__` (24) | — | `self.connect` | — |
| `PlanningClient.init_workspace` (45) | — | — | custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `PlanningClient.connect` (55) | — | `self.session.post` | — |
| `PlanningClient.define_scenario` (85) | `'post', '/planning/scenarios/define'` | `self._request`, `self._scenario_json` | custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `PlanningClient.open_project` (132) | — | `self.define_scenario` | advanced_api.ipynb, custom_configuration.ipynb, e06_01_agu_projeto_completo.ipynb, e06_02_agu_selecao_de_pais.ipynb, e07_01_projeto_original.ipynb, e07_02_projeto_redundancia.ipynb, example1_LTE_planning_basic.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb, example_5_Mesh_network.ipynb, exemple_4_Mesh_basic.ipynb, graph_planning.ipynb |
| `PlanningClient.antenna_path` (176) | — | `self._library_path` | — |
| `PlanningClient.metric_path` (180) | — | `self._library_path` | — |
| `PlanningClient.evaluate_result` (194) | `'post', '/planning/results/evaluate'` | `self._request` | custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |

### dependencies.py

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `network_dependencies` (5) | — | — | — |

### evaluation_view.py

SDK/library imports: `local_io`.

Private supporting functions/methods: `EvaluationView._repr_html_`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `EvaluationView.__init__` (9) | — | — | — |
| `EvaluationView.to_html` (12) | — | `json.dumps` | — |
| `EvaluationView.save_html` (23) | — | `path.write_text`, `self.to_html` | — |

### extended_project.py

SDK/library imports: `antenna_placements`, `local_io`, `project`, `topology`.

Private supporting functions/methods: `_merge`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `ExtendedPlanningProject.__init__` (38) | — | `self.extension_path.is_relative_to`, `self.path.is_relative_to`, `self.source.path.is_relative_to` | — |
| `ExtendedPlanningProject.prepare` (49) | — | `(stage / 'features.json').write_text`, `(stage / 'nodes.csv').open`, `(stage / 'replacement_report.json').write_text`, `(stage / 'scenario.toml').write_text`, `json.dumps`, `json.loads`, `load_scenario_bundle`, `placements.read_bytes`, `previous_report.read_text`, `report_path.read_text`, `self.extension_path.read_bytes`, `self.extension_path.read_text`, `self.features_path.exists`, `self.load_features`, `self.scenario_path.exists`, `self.source.features_path.exists`, `self.source.load_features`, `self.source.load_result`, `self.source.scenario_path.read_bytes`, `self.source.scenario_path.read_text`, `source_csv.open`, `source_csv.read_bytes`, `tomlkit.dumps` | e07_02_projeto_redundancia.ipynb, e13_replanejamento.ipynb, example_3_LTE_hybrid.ipynb |

### installed_diagnosis.py

SDK/library imports: `baseline`, `baseline_features`, `rssi_model`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `configuration_hash` (13) | — | `json.dumps` | — |
| `evaluate_links` (18) | — | `ExpressionModel.load`, `baseline.data_path.read_bytes`, `baseline.enriched_features_path.read_text`, `baseline.model_path.read_bytes`, `evaluate_model`, `json.loads`, `project.result_path.read_bytes` | e09_diagnostico_bro.ipynb, e13_diagnostico.ipynb |
| `load_diagnosis` (100) | — | `(project.path / 'evaluation.json').read_text`, `json.loads`, `project.result_path.read_bytes` | — |
| `path_diagnosis` (110) | — | — | — |

### installed_project.py

SDK/library imports: `attachments`, `baseline`, `installed_diagnosis`, `link_browser`, `link_panel`, `local_io`, `network_view`, `project`, `reconfiguration`.

Private supporting functions/methods: `InstalledNetworkProject._installed_links`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `InstalledNetworkProject.export_scenario` (17) | — | `load_scenario_bundle` | advanced_api.ipynb, custom_configuration-checkpoint.ipynb |
| `InstalledNetworkProject.enriched_features_path` (22) | — | — | — |
| `InstalledNetworkProject.extract_features` (40) | — | `self._installed_links`, `self.load_features` | e09_diagnostico_bro.ipynb, e13_diagnostico.ipynb |
| `InstalledNetworkProject.link` (60) | — | — | — |
| `InstalledNetworkProject.inspect_links` (65) | — | `self._installed_links` | e09_diagnostico_bro.ipynb, e13_diagnostico.ipynb |
| `InstalledNetworkProject.enrich_features` (73) | — | `baseline._file(measurements).read_text`, `baseline.measurements_path.read_text`, `json.loads`, `self._installed_links`, `self.export_scenario` | e08_baseline_tecnologia.ipynb, e09_diagnostico_bro.ipynb, e13_diagnostico.ipynb |
| `InstalledNetworkProject.import_topology` (131) | — | `load_scenario_bundle`, `self.save_result` | e09_diagnostico_bro.ipynb, e13_diagnostico.ipynb |
| `InstalledNetworkProject.path_to_backbone` (201) | — | `self.load_result` | — |
| `InstalledNetworkProject.evaluate_links` (218) | — | `evaluate_links` | e09_diagnostico_bro.ipynb, e13_diagnostico.ipynb |
| `InstalledNetworkProject.diagnose_path` (222) | — | `load_diagnosis` | — |
| `InstalledNetworkProject.attached_equipment` (226) | — | `load_attached_equipment` | — |
| `InstalledNetworkProject.preview_reconfiguration` (231) | — | `preview_reconfiguration` | — |
| `InstalledNetworkProject.load_reconfiguration` (236) | — | `load_reconfiguration` | e13_diagnostico.ipynb, e13_replanejamento.ipynb |
| `InstalledNetworkProject.review_reconfiguration` (241) | — | `self.show_topology` | e13_diagnostico.ipynb |
| `InstalledNetworkProject.show_topology` (252) | — | `load_attached_equipment`, `load_diagnosis`, `self.load_result` | e09_diagnostico_bro.ipynb, e13_diagnostico.ipynb |

### link_browser.py

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `prepare_link` (6) | — | — | — |
| `LinkBrowser.__init__` (55) | — | — | — |
| `LinkBrowser.current` (65) | — | — | — |
| `LinkBrowser.select` (68) | — | `self.scenario.link` | — |
| `LinkBrowser.next` (80) | — | `self.select` | — |
| `LinkBrowser.previous` (85) | — | `self.select` | — |

### link_panel.py

SDK/library imports: `link_browser`.

Private supporting functions/methods: `LinkInspectionPanel._endpoints`, `LinkInspectionPanel._endpoint_list_changed`, `LinkInspectionPanel._endpoint_changed`, `LinkInspectionPanel._label`, `LinkInspectionPanel._update_controls`, `LinkInspectionPanel._selection_changed`, `LinkInspectionPanel._move`, `LinkInspectionPanel._inspect`, `LinkInspectionPanel._render`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `LinkInspectionPanel.__init__` (26) | — | `self._endpoints`, `self._label`, `self._move`, `self._render`, `self._update_controls`, `self.endpoint.observe`, `self.endpoint_list.observe`, `self.links.observe`, `self.next.on_click`, `self.previous.on_click`, `self.refresh.on_click`, `self.view.observe` | — |
| `LinkInspectionPanel.current` (124) | — | — | — |
| `LinkInspectionPanel.show` (128) | — | — | — |

### link_replanning.py

SDK/library imports: `installed_project`, `local_io`, `project`, `session`, `visualization`.

Private supporting functions/methods: `_read`, `_key`, `LinkReplanningProject._settings`, `LinkReplanningProject._session`, `LinkReplanningProject._poles`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `LinkReplanningProject.__init__` (32) | — | `self.path.is_relative_to`, `self.source.path.is_relative_to` | — |
| `LinkReplanningProject.prepare` (65) | — | `(self.path / 'attached_equipment.csv').open`, `(self.path / 'nodes.csv').open`, `json.dumps`, `poles_path.read_bytes`, `save_result`, `save_scenario`, `self._session`, `self._settings`, `self.result_path.exists`, `self.save_features`, `self.save_result`, `self.scenario_path.exists`, `self.source._installed_links`, `self.source.attached_equipment`, `self.source.export_scenario`, `self.source.features_path.exists`, `self.source.load_features`, `self.source.load_reconfiguration`, `self.source.load_result`, `self.source.path_to_backbone`, `self.source.scenario_path.read_text`, `source_csv.open` | e07_02_projeto_redundancia.ipynb, e13_replanejamento.ipynb, example_3_LTE_hybrid.ipynb |
| `LinkReplanningProject.replan_links` (188) | — | `save_result`, `save_scenario`, `self._poles`, `self._session`, `self._settings`, `self.save_features`, `self.save_result` | e13_replanejamento.ipynb |
| `LinkReplanningProject.show_prepared_network` (262) | — | — | e13_replanejamento.ipynb |
| `LinkReplanningProject.show_network` (268) | — | `self.load_result` | e06_01_agu_projeto_completo.ipynb, e07_01_projeto_original.ipynb, e07_02_projeto_redundancia.ipynb, e13_replanejamento.ipynb, example_5_Mesh_network.ipynb |
| `LinkReplanningProject.show_link_candidates` (279) | — | — | e13_replanejamento.ipynb |
| `LinkReplanningProject.show_link_solution` (284) | — | — | e13_replanejamento.ipynb |

### local_io.py

SDK/library imports: `antenna_placements`.

Private supporting functions/methods: `_apply_interface_overrides`, `_read_instances`, `_instantiate_sites`, `_plain`, `_toml_value`, `_first_present`, `_clean_id`, `_is_blank`, `_optional_float`, `_rank_value`, `_bool_value`, `_max_links_value`, `_parsed_scalar`, `_drop_none`, `_json_value`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `load_antenna_library` (13) | — | `Path(path).expanduser().read_text` | — |
| `load_metric_spec` (21) | — | `Path(path).expanduser().read_text` | — |
| `save_result` (28) | — | `json.dumps`, `path.write_text` | custom_configuration.ipynb, e06_01_agu_projeto_completo.ipynb, e07_01_projeto_original.ipynb, e07_02_projeto_redundancia.ipynb, example1_LTE_planning_basic.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb, example_5_Mesh_network.ipynb, graph_planning.ipynb, custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `load_result` (43) | — | `Path(path).expanduser().read_text`, `json.loads` | custom_configuration.ipynb, e06_01_agu_projeto_completo.ipynb, e06_02_agu_selecao_de_pais.ipynb, example1_LTE_planning_basic.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb, example_5_Mesh_network.ipynb, graph_planning.ipynb, custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `save_scenario` (51) | — | `path.write_text`, `tomlkit.dumps` | advanced_api.ipynb |
| `load_scenario_bundle` (62) | — | `apply_antenna_placements`, `path.read_text` | custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `load_poles_bundle` (91) | — | `load_scenario_bundle`, `path.read_text` | — |

### mesh_artifacts.py

SDK/library imports: `cisei_planning_sdk.local_io`.

Private supporting functions/methods: `_snapshot`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `load_mesh_artifact` (23) | — | `load_result` | — |
| `compact_mesh_result` (27) | — | `save_result` | — |
| `save_mesh_artifacts` (70) | — | — | — |

### mesh_iterations_view.py

SDK/library imports: `network_view`.

Private supporting functions/methods: `MeshIterationsView._repr_html_`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `MeshIterationsView.__init__` (10) | — | `self.snapshots.append` | — |
| `MeshIterationsView.payload` (29) | — | — | — |
| `MeshIterationsView.to_html` (35) | — | `json.dumps`, `self.payload` | — |
| `MeshSolutionView.__init__` (51) | — | — | — |

### mesh_path_panel.py

SDK/library imports: `mesh_artifacts`, `mesh_progress`, `mesh_studies_view`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `mesh_path_panel` (3) | `'post', path + '/path_options'`; `'post', f"{path}/expansions/{proposal['run_id']}/apply_path"` | `load_parents`, `save_mesh_artifacts` | — |

### mesh_progress.py

Private supporting functions/methods: `_box`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `run_with_progress` (45) | `'post', path`; `'post', path`; `'get', path + '/progress'` | — | — |
| `run_expansion` (93) | `'post', path`; `'get', url` | — | — |

### mesh_studies_view.py

SDK/library imports: `mesh_iterations_view`, `network_view`.

Private supporting functions/methods: `MeshStudiesView._repr_html_`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `proposal_view` (9) | — | — | — |
| `MeshStudiesView.__init__` (21) | — | `self.steps.append` | — |
| `MeshStudiesView.to_html` (48) | — | `json.dumps` | — |

### metrics_view.py

SDK/library imports: `evaluation_view`.

Private supporting functions/methods: `MetricsView._repr_html_`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `MetricsView.__init__` (7) | — | — | — |

### network_view.py

SDK/library imports: `cisei_planning_sdk.dependencies`, `reconfiguration_view`.

Private supporting functions/methods: `NetworkView._repr_html_`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `NetworkView.__init__` (10) | — | `network_dependencies` | — |
| `NetworkView.to_html` (31) | — | `json.dumps`, `self.result.get` | — |
| `NetworkView.save_html` (49) | — | `path.write_text`, `self.to_html` | — |

### project.py

SDK/library imports: `attachments`, `cisei_planning_sdk.dependencies`, `cisei_planning_sdk.local_io`, `cisei_planning_sdk.network_view`, `cisei_planning_sdk.visualization`, `local_io`.

Private supporting functions/methods: `PlanningProject.__post_init__`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `PlanningProject.scenario_path` (27) | — | — | advanced_api.ipynb |
| `PlanningProject.name` (31) | — | — | custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `PlanningProject.features_path` (35) | — | — | — |
| `PlanningProject.result_path` (39) | — | — | — |
| `PlanningProject.load_features` (42) | — | `json.loads`, `self.features_path.read_text` | — |
| `PlanningProject.save_features` (45) | — | `json.dumps`, `self.features_path.parent.mkdir` | — |
| `PlanningProject.save_result` (61) | — | `save_result` | custom_configuration.ipynb, e06_01_agu_projeto_completo.ipynb, e07_01_projeto_original.ipynb, e07_02_projeto_redundancia.ipynb, example1_LTE_planning_basic.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb, example_5_Mesh_network.ipynb, graph_planning.ipynb, custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `PlanningProject.load_result` (64) | — | `load_result` | custom_configuration.ipynb, e06_01_agu_projeto_completo.ipynb, e06_02_agu_selecao_de_pais.ipynb, example1_LTE_planning_basic.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb, example_5_Mesh_network.ipynb, graph_planning.ipynb, custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `PlanningProject.save_scenario` (67) | — | `save_scenario` | advanced_api.ipynb |
| `PlanningProject.show_network` (70) | — | `self.load_result` | e06_01_agu_projeto_completo.ipynb, e07_01_projeto_original.ipynb, e07_02_projeto_redundancia.ipynb, e13_replanejamento.ipynb, example_5_Mesh_network.ipynb |
| `PlanningProject.import_solution` (75) | — | `(self.path / filename).open`, `load_attached_equipment`, `load_scenario_bundle`, `self.load_result`, `self.load_result().get`, `self.result_path.exists`, `self.save_result`, `self.save_scenario`, `self.scenario_path.exists`, `self.scenario_path.is_file` | e06_02_agu_selecao_de_pais.ipynb |
| `PlanningProject.show_dependencies` (119) | — | `self.load_result` | e07_01_projeto_original.ipynb, e07_02_projeto_redundancia.ipynb |
| `PlanningProject.save_redundancy_selection` (128) | — | `json.dumps`, `json.loads`, `network_dependencies`, `path.write_text`, `self.result_path.read_bytes` | e07_01_projeto_original.ipynb |

### reconfiguration.py

SDK/library imports: `installed_diagnosis`.

Private supporting functions/methods: `_digest`, `_impact`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `jupyter_destinations` (10) | — | — | — |
| `review_context` (32) | — | `project.result_path.read_bytes` | — |
| `preview_reconfiguration` (100) | — | — | — |
| `load_reconfiguration` (137) | — | `Path(path).expanduser().read_text`, `json.loads`, `preview_reconfiguration` | e13_diagnostico.ipynb, e13_replanejamento.ipynb |
| `compact_reconfiguration` (158) | — | — | — |
| `review_data` (166) | — | `preview_reconfiguration` | — |

### reconfiguration_view.py

No explicitly declared public functions/methods; inspect reexports and module imports.

### rssi_model.py

Private supporting functions/methods: `_to_ns`, `_build_matrix`, `_project_bounds`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `classify_rssi` (17) | — | — | — |
| `load_json` (32) | — | `json.load`, `open` | — |
| `load_jsonl` (40) | — | `json.loads`, `open` | — |
| `get_nested` (50) | — | — | — |
| `is_number` (59) | — | — | — |
| `filter_records_by_feature` (69) | — | — | — |
| `filter_records_by_many` (104) | — | — | — |
| `eq` (130) | — | — | — |
| `ne` (134) | — | — | — |
| `gt` (138) | — | — | — |
| `ge` (142) | — | — | — |
| `lt` (146) | — | — | — |
| `le` (150) | — | — | — |
| `eval_expr` (154) | — | — | — |
| `ExpressionModel.to_dict` (202) | — | `self.fixed_coeffs.items`, `self.learned_coeffs.items` | — |
| `ExpressionModel.from_dict` (214) | — | — | — |
| `ExpressionModel.save` (238) | — | `json.dump`, `path.open`, `self.to_dict` | — |
| `ExpressionModel.load` (244) | — | `json.load`, `path.open` | planning_sdk-checkpoint.ipynb |
| `ExpressionModel.predict` (252) | — | `self.fixed_coeffs.get`, `self.fixed_terms.items`, `self.learned_coeffs.get`, `self.learned_terms.items` | — |
| `ExpressionModel.explain` (269) | — | `self.fixed_coeffs.get`, `self.fixed_terms.items`, `self.learned_coeffs.get`, `self.learned_terms.items` | — |
| `ExpressionModel.residual` (303) | — | `self.predict` | — |
| `fit_expression_model` (377) | — | — | — |
| `residuals` (491) | — | — | — |
| `evaluate_model` (500) | — | — | — |
| `describe_residuals` (535) | — | — | — |
| `add_model_field` (545) | — | — | — |

### session.py

SDK/library imports: `attachments`, `cisei_planning_sdk.link_browser`, `cisei_planning_sdk.link_panel`, `cisei_planning_sdk.local_io`, `cisei_planning_sdk.mesh_artifacts`, `cisei_planning_sdk.mesh_progress`, `cisei_planning_sdk.visualization`, `mesh_artifacts`, `mesh_iterations_view`, `mesh_path_panel`, `mesh_studies_view`.

Private supporting functions/methods: `ScenarioSession._mesh_network_body`, `ScenarioSession._feature_file_state`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `ScenarioSession.add_repeaters` (70) | `'post', path + '/add_repeaters'` | `save_mesh_artifacts`, `self._mesh_network_body`, `self.client._request`, `self.project.load_result`, `self.project.result_path.exists`, `self.project.save_result`, `self.save_feature_cache` | e06_01_agu_projeto_completo.ipynb, example_5_Mesh_network.ipynb |
| `ScenarioSession.load_mesh_expansion` (125) | `'post', f'/planning/scenarios/{self.scenario_id}/mesh/load_expansion'` | `self.client._request`, `self.project.load_result`, `self.project.save_result` | e06_01_agu_projeto_completo.ipynb |
| `ScenarioSession.remove_unused_repeaters` (144) | `'post', f'/planning/scenarios/{self.scenario_id}/mesh/remove_unused_repeaters'` | `self.client._request` | e06_01_agu_projeto_completo.ipynb, example_5_Mesh_network.ipynb |
| `ScenarioSession.plan_mesh_network` (153) | `'post', f'/planning/scenarios/{self.scenario_id}/mesh/plan_network'` | `save_mesh_artifacts`, `self._mesh_network_body`, `self.client._request`, `self.save_feature_cache` | — |
| `ScenarioSession.show_mesh_network` (170) | — | — | e06_01_agu_projeto_completo.ipynb, e06_02_agu_selecao_de_pais.ipynb, example_5_Mesh_network.ipynb |
| `ScenarioSession.show_mesh_iterations` (187) | — | `load_mesh_artifact` | e06_01_agu_projeto_completo.ipynb, example_5_Mesh_network.ipynb |
| `ScenarioSession.show_mesh_study` (206) | — | `load_mesh_artifact`, `self.project.load_result`, `self.project.result_path.exists` | e06_01_agu_projeto_completo.ipynb |
| `ScenarioSession.plan_mesh_link` (255) | `'post', f'/planning/scenarios/{self.scenario_id}/mesh/plan_link'` | `load_poles_bundle`, `self.client._request`, `self.project.save_result`, `self.project.scenario_path.read_text`, `self.save_feature_cache` | exemple_4_Mesh_basic.ipynb |
| `ScenarioSession.show_mesh_link` (293) | — | `self.result.get` | exemple_4_Mesh_basic.ipynb |
| `ScenarioSession.show_mesh_candidates` (329) | — | `self.show_mesh_link` | exemple_4_Mesh_basic.ipynb |
| `ScenarioSession.show_network` (333) | — | `self.export_result` | e06_01_agu_projeto_completo.ipynb, e07_01_projeto_original.ipynb, e07_02_projeto_redundancia.ipynb, e13_replanejamento.ipynb, example_5_Mesh_network.ipynb |
| `ScenarioSession.link` (346) | — | — | — |
| `ScenarioSession.browse_links` (356) | — | — | — |
| `ScenarioSession.show_link_browser` (361) | — | — | example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb |
| `ScenarioSession.get_candidate_links` (374) | — | `self.get_candidate_edges` | example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb |
| `ScenarioSession.get_solution_links` (383) | — | `self.get_candidate_edges`, `self.get_solution` | example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb |
| `ScenarioSession.import_feature_cache` (396) | `'post', f'/planning/scenarios/{self.scenario_id}/features/cache'` | `self.client._request` | — |
| `ScenarioSession.export_feature_cache` (401) | `'get', f'/planning/scenarios/{self.scenario_id}/features/cache'` | `self.client._request` | — |
| `ScenarioSession.save_feature_cache` (405) | `'get', endpoint`; `'get', endpoint` | `self._feature_file_state`, `self.client._request`, `self.project.load_features`, `self.project.save_features` | — |
| `ScenarioSession.ok` (436) | — | — | custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `ScenarioSession.upload_configuration` (440) | `'post', f'/planning/scenarios/{self.scenario_id}/configuration'` | `load_antenna_library`, `load_metric_spec`, `self.client._request`, `self.client.antenna_path`, `self.client.metric_path` | custom_configuration.ipynb, e06_01_agu_projeto_completo.ipynb, custom_configuration-checkpoint.ipynb |
| `ScenarioSession.refresh` (472) | `'get', f'/planning/scenarios/{self.scenario_id}'` | `self.client._request` | graph_planning-checkpoint.ipynb |
| `ScenarioSession.build_candidate_edges` (489) | `'post', f'/planning/scenarios/{self.scenario_id}/candidate_edges/build'` | `self.client._request` | custom_configuration.ipynb, e06_01_agu_projeto_completo.ipynb, e07_01_projeto_original.ipynb, e07_02_projeto_redundancia.ipynb, example1_LTE_planning_basic.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb, example_5_Mesh_network.ipynb, graph_planning.ipynb, custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `ScenarioSession.get_candidate_edges` (531) | `'get', f'/planning/scenarios/{self.scenario_id}/candidate_edges'` | `self.client._request` | — |
| `ScenarioSession.compute_metrics` (546) | `'post', f'/planning/scenarios/{self.scenario_id}/metrics/compute'` | `self.client._request`, `self.metrics.get`, `self.save_feature_cache` | custom_configuration.ipynb, e06_01_agu_projeto_completo.ipynb, e07_01_projeto_original.ipynb, e07_02_projeto_redundancia.ipynb, example1_LTE_planning_basic.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb, example_5_Mesh_network.ipynb, graph_planning.ipynb, custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `ScenarioSession.get_metrics` (614) | `'get', f'/planning/scenarios/{self.scenario_id}/metrics'` | `self.client._request` | graph_planning-checkpoint.ipynb |
| `ScenarioSession.show_metrics` (634) | — | `self.get_metrics` | example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb |
| `ScenarioSession.solve` (646) | `'post', f'/planning/scenarios/{self.scenario_id}/solution/solve'` | `self.client._request`, `self.result.items` | custom_configuration.ipynb, e06_01_agu_projeto_completo.ipynb, e07_01_projeto_original.ipynb, e07_02_projeto_redundancia.ipynb, example1_LTE_planning_basic.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb, example_5_Mesh_network.ipynb, graph_planning.ipynb, custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `ScenarioSession.get_solution` (679) | `'get', f'/planning/scenarios/{self.scenario_id}/solution'` | `self.client._request` | custom_configuration-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `ScenarioSession.set_edge_metrics` (693) | `'post', f'/planning/scenarios/{self.scenario_id}/metrics/compute'` | `self.client._request` | graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `ScenarioSession.show_evaluation` (721) | — | `self.evaluate` | e08_baseline_tecnologia.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb |
| `ScenarioSession.evaluate` (743) | `'get', f'/planning/scenarios/{self.scenario_id}/evaluation'` | `self.client._request` | custom_configuration.ipynb, e08_baseline_tecnologia.ipynb, example1_LTE_planning_basic.ipynb, graph_planning.ipynb, custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `ScenarioSession.export_result` (776) | `'get', f'/planning/scenarios/{self.scenario_id}/export/result'` | `self.client._request` | example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb, custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `ScenarioSession.evaluate_paths` (820) | `'post', f'/planning/scenarios/{self.scenario_id}/paths/score'` | `load_attached_equipment`, `self.client._request`, `self.client.metric_path`, `self.client.metric_path(metric).read_text`, `self.export_result` | e06_01_agu_projeto_completo.ipynb |
| `ScenarioSession.network_metric` (835) | `'post', '/planning/results/network-metric'` | `load_attached_equipment`, `self.client._request`, `self.client.metric_path`, `self.client.metric_path(metric).read_text` | e06_01_agu_projeto_completo.ipynb, e06_02_agu_selecao_de_pais.ipynb |
| `ScenarioSession.optimize_parents` (860) | `'post', '/planning/results/optimize-parents'` | `load_attached_equipment`, `network_metric.endswith`, `self.client._request`, `self.client.metric_path`, `self.client.metric_path(network_metric).read_text`, `self.client.metric_path(path_metric).read_text` | e06_02_agu_selecao_de_pais.ipynb |
| `ScenarioSession.save_result` (880) | — | `save_mesh_artifacts`, `self.evaluate_paths`, `self.export_result`, `self.project.save_result` | custom_configuration.ipynb, e06_01_agu_projeto_completo.ipynb, e07_01_projeto_original.ipynb, e07_02_projeto_redundancia.ipynb, example1_LTE_planning_basic.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb, example_5_Mesh_network.ipynb, graph_planning.ipynb, custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `ScenarioSession.load_result` (906) | — | `self.project.load_result` | custom_configuration.ipynb, e06_01_agu_projeto_completo.ipynb, e06_02_agu_selecao_de_pais.ipynb, example1_LTE_planning_basic.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb, example_5_Mesh_network.ipynb, graph_planning.ipynb, custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `ScenarioSession.export_scenario` (913) | `'get', f'/planning/scenarios/{self.scenario_id}/export/scenario'` | `self.client._request` | advanced_api.ipynb, custom_configuration-checkpoint.ipynb |

### topology.py

SDK/library imports: `dependencies`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `installed_edges` (5) | — | `network_dependencies` | — |

### visualization.py

SDK/library imports: `cisei_planning_sdk.evaluation_view`, `cisei_planning_sdk.metrics_view`, `cisei_planning_sdk.network_view`.

Private supporting functions/methods: `_plot_network_matplotlib`.

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `show_metrics` (6) | — | — | example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb |
| `show_evaluation` (18) | — | — | e08_baseline_tecnologia.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb |
| `plot_network` (129) | — | — | custom_configuration.ipynb, example1_LTE_planning_basic.ipynb, example_1_LTE_planning_and_link_inspection.ipynb, example_2_LTE_simulation.ipynb, example_3_LTE_hybrid.ipynb, graph_planning.ipynb |

### workspace.py

| Definition (source line) | Direct SDK requests | File IO / helpers called | Example notebook name hits |
| --- | --- | --- | --- |
| `init_workspace` (8) | — | `target.open` | custom_configuration-checkpoint.ipynb, graph_planning-checkpoint.ipynb, planning_sdk-checkpoint.ipynb |
| `locate_workspace` (53) | — | — | — |

### Step 5.2 verification

The server regression selection passed 216 tests in the Python 3.12 development
container, with seven existing Starlette deprecation warnings. Coverage includes
bounded continuation, automatic retries, job interruption, pending-decision
barriers, failed apply/discard publication, close/reopen restoration and approval
without repeating search or solve. The final advanced-Mesh selection passed 25 tests, including redesign after
metrics recalculation and proposal graph validation. Advanced SDK methods are now implemented in 5.3; optional UI imports remain pending.

Server responsibilities live in the existing `app/project_runtime/mesh.py` adapter
and the cohesive `mesh_operations.py` orchestration module. Shared durable
decision guards live in `cisei_lib/project_io/mesh_state.py`; operation execution
provides OS job leases and progress. Existing publication/checkpoint/restoration
code owns artifact persistence. The SDK changes here only teach generic delivery
and restore inventory handling about proposal artifacts and definite conflicts.

### Previous API isolation

The original scenario and prototype-schema HTTP interfaces remain activated,
but their route implementations are grouped under `app/legacy/`. Shared server
execution helpers/models live in `app/planning_support.py`; the project API
does not import legacy endpoint modules. This preserves the original SDK's HTTP
behavior without adding obsolete methods to SDK v2.

### Step 5.3 implementation

`MeshPlanning` now exposes server search/path options, bounded/unlimited
`add_repeaters` with retry profiles, operation inspection/waiting, saved link
proposals and apply/discard. SDK v2 uses project-bound background routes only;
it no longer calls the old synchronous repeater endpoint. The original SDK is
unchanged. No UI, Jupyter imports, planner algorithm or local validation was added.

The existing output-delivery request path recognizes a validated scheduling
acknowledgement while keeping its durable receipt pending. Polling reuses
`Project.recover_operation`, including verified downloads before final return.
Timeouts expose the operation ID without cancelling remote work. Proposal
inspection uses existing descriptor downloads; the API supplies the current
publication ID so recovery also works after restoring under a new project ID.

A source-only SDK wheel was built with the Windows Python setuptools backend.
The wheel excludes obsolete removed modules and imports its modern Mesh API
with backend, original SDK, IPython and widget imports blocked. Existing dirty
incremental build directories can retain deleted modules; clean release-build
handling remains recorded under M6 rather than shipping such a wheel.

Step 5.3 verification: 228 selected regression tests passed in the Python 3.12
development container, with seven existing Starlette deprecation warnings.
Includes 11 new headless SDK cases covering modern-only dispatch, retry budgets,
proposal apply/discard, timeout/progress, scheduling-response loss, local save
failure recovery, storage-only inspection and restoration under a new identity.
Definite scheduling prerequisite rejections surface as HTTP 409 rather than
ambiguous delivery errors. Syntax/documentation link checks also passed.

### Step 5.4 local viewers

`cisei_planning_sdk_v2.ui` explicitly exports `NetworkView` and `ProposalView`.
Core imports do not load UI, and UI does not import notebook/backend/original SDK
modules. One shared packaged HTML renderer supports latest-state inspection and
proposal overlays. It embeds drawing records, not raw features, scenarios or
historical rounds. No planning button or new API call was introduced.

The public [viewer contract](../../../project-contracts/local-viewers.md) defines
inputs, project loaders, layouts, snapshot semantics and HTML exports. Actual
paused Mesh and proposal artifacts are covered by offline generation tests.
Visual and notebook acceptance remain pending: headless browser commands returned
no page in this Windows sandbox, and Browser Use rejected the local file URL
under its URL security policy. No workaround was attempted after that rejection.

Step 5.4 implementation verification: 55 focused tests passed in the Python 3.12
development container, with one existing Starlette deprecation warning. Seven
new viewer tests cover actual paused Mesh/proposal artifacts, offline generation,
co-located record retention, safe text embedding, path containment and explicit
core/UI/notebook import boundaries. JavaScript syntax and documentation links
were checked. A fresh source-only wheel includes the HTML resource and renders
from that packaged resource with backend/original SDK/notebook imports blocked.
These checks do not establish browser interaction/layout or notebook acceptance;
those remain explicitly pending.

### First v2 example for viewer acceptance

`examples_v2` now contains the prefixed e06_01 notebook and the completed AGU-S
project copied from the user-provided Jupyter workspace. It preserves raw
features and the final result for immediate offline `NetworkView` review.
Modern input validation/build passed without issues; no planning was run.
The notebook starts offline and does not use legacy endpoints. Before enabling
a cache-reusing server run, the old standalone raw cache needs an explicit
server-side adoption workflow; the copied project has no modern delivery
receipts. Parameter provenance differences and distribution work are tracked
in the TODO. Existing examples and SDK distribution remain unchanged.

### Alternative CDN renderer for viewer review

Added explicitly imported `ui.VisNetworkView`, using vis-network directly (the
same browser engine as PyVis). User chose direct JavaScript because PyVis 0.3.2
unconditionally imports IPython. No new Python or bundled JavaScript dependency
was added. Shared artifact selection, safe JSON embedding, file saving and HTML
representation remain in the existing base viewer. The original SVG template is
unchanged. CDN version 9.1.2 is pinned and SHA-512-verified against the live file.

Topology mode uses overlap avoidance and supports dragging; geographic mode
preserves positions with dragging disabled. Selection, saved parent paths,
searchable records and explicit CDN failure feedback are included. Generated
`examples_v2/projects/v2_e06_agu_redesign/views/network_vis.html` from saved e06
results, retaining `views/network.html` as the separate SVG fallback. Notebook
adds only the alternative viewer cell; no planning was run.

- [ ] Review the new CDN viewer in the user's Chrome/notebook: spacing, actual
  pointer selection, CDN policy/access and layout readability.
- [ ] Existing SVG fallback: investigate its unconditional pointer capture on
  canvas press, which may retarget node/link clicks. Table selection remains
  separate. This change does not silently replace or modify the SVG renderer.
- [ ] Consider a vis-network proposal comparison renderer only after reviewing
  this alternative network view; existing ProposalView remains the SVG variant.

Alternative renderer verification: 11 focused viewer tests passed in the Python
3.12 development container (one existing Starlette warning). The CDN asset was
read independently and its SHA-512 matched the pinned script integrity value.
JavaScript syntax, notebook syntax, documentation links and a fresh source-only
wheel were checked. The wheel renders both templates with PyVis, NetworkX,
IPython, original SDK and backend imports blocked; core imports do not load UI.
A stubbed vis-network/DOM adapter smoke exercised selection, saved parent-path
highlighting, layout switching, labels/search and CDN-unavailable feedback.
It is a code-level check, not a real browser/physics/layout acceptance claim.
No notebook or real project planning was executed.

### Attached-equipment presentation and portable result metadata

Added purple equipment outlines and an attached-equipment section to node
inspection, joined by supplied device_id across interfaces. Brown still means
planner-added repeaters. GE-041 was an initial relay, not an inserted repeater;
its AMI equipment is now visible. Label scaling and layout behavior are unchanged.
A shared inlined UI component formats equipment tables for both renderers.

Modern result.json, Mesh stage reports and planning checkpoints include the
server-validated equipment inventory. Existing equipment IO/validation is reused;
no RF nodes, route costs or traffic calculations are added. Older reusable
results can gain missing metadata without another solve. The optional CSV/list
argument is presentation-only for old reports; modern viewers use output JSON.
Both e06 HTML exports and notebook constructors now explicitly supply the
existing CSV while leaving the copied historical result/cache/inputs intact.

Equipment verification: 73 focused tests passed in the Python 3.12 development
container, with one existing Starlette warning. Includes Graph/Cell/Mesh results,
paused stage artifacts, cached-result metadata backfill without solving, worker
reactivation, close/restore and UI input/import checks. Equipment is cached once
per active compilation and reset on activation/close; repeated output boundaries
do not reread the full compiled scenario or CSV. A fresh wheel includes the
shared inlined equipment component. A stubbed renderer check confirms 32 purple
radios, all 39 e06 equipment records, GE-041's AMI details and unchanged brown
inserted-repeater outlines. This is not a new real-browser acceptance claim.
The copied e06 result/cache/CSV hashes remain unchanged; no e06 replanning ran.

### Parent-link metric in node inspection

Both network viewers now show the selected node's saved parent-link metric
separately from its accumulated rank. Endpoint order is handled without
recalculating costs; missing values remain unavailable and zero is preserved.
The matched edge is also included in complete selection details. Regenerated
both e06 HTML exports without changing label/layout behavior or saved results.
Verification: 11 focused viewer tests passed (one existing Starlette warning);
JavaScript adapter checks covered actual GE-041 metric=1, reversed endpoints,
zero, missing metric/edge and root-without-parent cases. Equipment highlighting
and details checks still pass. No e06 replanning was performed.

### JavaScript hideable replanning toolbar

User clarified that optional replanning tools need a hideable JavaScript toolbar
inside the current view, independently of deciding live notebook bindings. Added
a single toggle and an initially hidden overlay container to VisNetworkView.
Selected-interface/current-parent context follows selection. Close/Escape hide
it without resetting viewport or selection. Exported HTML explicitly remains
read-only; live planning tools and proposal controls are not implemented by
this container change. The SVG fallback and table/layout/label behavior are
unchanged. Regenerated e06 network_vis.html without planning.

Verification: 11 focused viewer tests passed (one existing Starlette warning);
JavaScript syntax and a stubbed adapter check cover hidden/open/close/Escape,
context updates and preservation of selection/viewport. Existing equipment
outline/details checks remain passing. Browser layout review is still pending.

### Read-only HTML confirmed; replanning toolbar removed

This supersedes the hideable replanning-container experiment above. User chose
HTML as a pure viewer and deferred discussion of Jupyter link-replanning controls.
Removed the toolbar markup, styling, selection context and event bindings.
The records table is now initially hidden, with a Browse/Hide toggle; a responsive
canvas/info-panel height reclaims its space. Resize explicitly preserves camera
centre/scale and does not reset selection, fit or rerun layout. Search reveals
its records. Regenerated only the e06 vis-network HTML; no planning was run.

Verification: 11 focused viewer tests passed with one existing Starlette warning.
JavaScript syntax and a stubbed adapter check cover default hidden state, open/
close, canvas layout class, preserved camera/selection and search results.
Equipment outlining/details checks remain passing. Actual browser layout review
remains a user acceptance step. No Jupyter control was implemented.

### Agreed next increment: manual replanning controls

The public advanced-Mesh contract now records the accepted focused Jupyter
control layout and live pole-budget summary. First expose/validate the missing
sector/pole controls in the modern server option model, document effective
settings and distinguish path count from pole count. Then implement the separate
Jupyter source/parent selectors, configuration state, proposal execution and
Apply/Discard. HTML remains read-only and shows only the proposed link for this
workflow. No algorithm change is part of this agreement.


### Mesh quality policy prerequisite implemented

Mesh now separates segment_threshold (quality target) from optional explicit
hard_limit (fallback acceptance ceiling). Target searches and configured deeper
retries precede fallback acceptance. Bounded runs pause without accepting
fallbacks early; saved earlier studies remain eligible after later failed or
worse searches. New expansion calls revisit weak connections. Reports identify
weak segments and affected required interfaces; final solve defaults and saved
checkpoints preserve the acceptance policy. Explicit solve limits above a
configured hard limit are rejected. Existing SDK operation options carry the
new setting; no client-side planning logic was added.

The e06 saved-data migration and executable Jupyter control/notebook remain
next steps. Existing e06 input and result thresholds were not changed.

Verification for the quality-policy increment: 9 focused policy tests passed;
50 selected project/SDK/advanced-Mesh regression tests passed; 43 core/advanced
Mesh tests passed; 23 link-search/progress tests passed in container Python 3.12.
These suites overlap. Existing Starlette deprecation warnings remain. Tests
cover explicit-limit rejection, deferred acceptance after cold retry recovery,
weak-node replanning, saved earlier fallback preservation, manual proposals and
final solve/prune/reopening. No notebook execution is claimed for this increment.


### Completed e06 legacy-data conversion

- [x] Added explicit server-side offline conversion in
  app/project_runtime/legacy_mesh_migration.py, producing an ordinary restore
  archive in a new destination. Source result/cache bytes remain unchanged.
- [x] Validate required radio identity/configuration, effective placements,
  positions, parent graph, metric inventory and explicit selected-link limit.
  Preserve exact saved parents, ranks, topology and costs; never search/solve.
- [x] Added opaque SDK restore(archive=...) IO using the existing restore API;
  existing receipt-based restoration remains supported. No legacy planning
  endpoint or planner dependency was added to SDK v2.
- [x] Created examples_v2/projects/v2_e06_agu_redesign_migrated with copied inputs,
  migration.zip, audit and README. Approved target=3.25, hard_limit=6.54.
  The original saved limit 5.5 did not cover one final edge (6.530929590316129).
  Preserve all 58 interfaces, 57 links, 8,426 feature records and 39 attachments.
  Five weak links affect 16 required interfaces; all remain connected.
- [x] Updated the e06 notebook to restore/activate instead of rebuild/replan;
  planning remains opt-in. Executed all 25 cells in the container kernel with
  server operations disabled, saving the executed smoke copy under /tmp.
  Separate integration tests exercise actual restore API, activation and cold
  reopening of e06 while search, RF calculation and solve are prohibited.
- [x] Implement the focused Jupyter replanning control and execute its active
  workflow in the notebook. This conversion does not claim that UI is finished.

The initial archive is tied to its declared workspace-relative input path.
Feature-source URLs are preserved; changing the URL can cause cache misses.

Verification: migration/restore suite 11 passed; final migration-specific run
3 passed after additional placement/metric checks. The e06 cache records were
compared in full, not only counted. Notebook smoke run executed all 25 cells
in Python 3.12 with server workflow disabled. Existing Starlette warning remains.

Notebook default corrected for user testing: server restore/activation enabled,
known network-service:8080 and features:8080 defaults retained, planning disabled.
Earlier offline smoke execution predates this default change; live execution
was not repeated for this notebook-default edit.

Viewer decision: e06 notebook now uses VisNetworkView exclusively for saved
and restored/current networks. Removed the duplicate SVG and legacy proposal
viewer cells; existing SDK NetworkView/ProposalView remain for possible future
use. Active proposal UI remains a separate Jupyter implementation task.


### Focused Jupyter replanning example implemented

The e06 notebook now demonstrates normal saved-project opening, a vis-network
snapshot, one Jupyter LinkReplanningControl, optional change_config and explicit
Close. Migration internals, batch stages and SVG/proposal fallback viewers were
removed from the user notebook. Its purpose is manual fine tuning, not migration
verification or complete network recomputation.

The optional cisei_planning_sdk_v2.jupyter import owns ipywidgets/IPython. Core
and read-only HTML imports remain separate. The control uses public SDK calls
for source/parent eligibility, proposals and decisions, and renders delivered
link-study artifacts using vis-network. Pending decisions lock new proposals;
refresh recovers files without rerunning search. Existing pending proposals are
recovered before input sync on reopening. Apply shows the latest accepted network;
Discard preserves it. Ordinary API calls and file workflows remain available.

The server now exposes/validates pole-search options, preserves Mesh's all-sector
default, sorts parents by (rank, ID), and keeps older omitted-default checkpoint
provenance compatible. Widgets show five common settings and a per-expansion
active-sector pole budget; advanced settings stay in change_config and a
collapsed summary. Target/fallback status is explicit when reviewing a proposal.

Real-kernel acceptance test executes the delivered notebook against the ordinary
hub/worker routes in isolated TestClient storage: restore e06, render widget/view,
select the documented cached direct connection, Propose, Discard, Propose, Apply,
show latest network and Close. External RF requests are forbidden for this test.
Browser visual acceptance remains the user's review; kernel/widget execution is
not a claim that browser rendering has been visually inspected.


Verification for the focused Jupyter example: 72 selected regression tests passed
in container Python 3.12. The final notebook/control acceptance run passed all
7 tests, including execution of the actual notebook in a real Python kernel,
file-delivery failure/recovery without a second search, no-applicable-proposal
feedback and pending-proposal reopening. An additional focused test confirmed
Apply can change the parent, not merely reapply an identical link. Suites overlap.
The known Starlette deprecation warning remains. Read-only HTML browser layout
still requires human visual acceptance; no browser visual review is claimed.

Remaining recovery enhancement: automatic discovery/selection of an operation
that is still running after a complete kernel restart. Same-control operation-ID
recovery and reopening of completed pending decisions are implemented and tested.


### Rejected-search inspection and visible acceptance limit

Added an editable Hard limit beside Quality target in the Jupyter control.
An unset hard limit displays the effective target boundary without silently
creating fallback permission. The server remains authoritative for validation.
Unacceptable searches now render the delivered best returned link study and its
segment metrics as read-only evidence, with the worst segment, target and hard
limit in the status. Apply remains disabled; search settings stay editable.
Refreshing does not reset a still-eligible selected parent. Changing a limit
requires a new explicit proposal search; an old rejected result is not applied.
The user notebook now recommends a problematic radio (GE-035), not the cached
perfect-link smoke test retained only in automated kernel testing.

Verification: all 7 notebook/control tests passed, including real-kernel
execution, rejected-path display, disabled Apply, editable hard limit, preserved
parent selection and successful reproposal after increasing the limit. Existing
Starlette deprecation warning remains.


### Proposal introducing new repeaters: strict JSON failure fixed

Reproduced the reported `Out of range float values ... inf` with a proposal
that adds a previously unused pole. New trial.repeater_sites held internal
unplanned/unlimited sentinels, whereas direct-link tests had an empty list.
Canonicalize this configuration field using the existing scenario/result JSON
representation before exposing it in the returned step. Actual RF metrics still
must be finite and >= 1; the fix does not turn infinite link costs into valid ones.
Regression checks a new-repeater proposal, strict JSON, cold reopening and Apply.

The operation journal showed the user's attempts as completed server failures,
not pending local delivery failures. The control now distinguishes structured
server failure from delivery problems and does not recommend recovering a success
that never happened. It clears an older link diagram while a new search runs and
after a failed search, avoiding stale output under the current request controls.
A new explicit proposal attempt is needed after the server fix; Refresh does not
rerun a failed operation. Existing accepted topology remains unchanged on failure.

Verification: reproduced the exact inf error before the fix. New-repeater
proposal now passes strict JSON, cold reopen and Apply. Final targeted suite
7 passed, and 25 advanced-Mesh regressions passed; the prior UI expectation
for generic local-failure wording was updated to structured server failure.
Existing Starlette warning remains. No live user proposal was retried/applied.


## User acceptance and remaining migration - 2026-11-25

The user found and applied an improved connection for AGU-S-GE-035 through the
Jupyter control, inspected the automatically displayed updated network, and
explicitly accepted the feature. The result improved relative to the hard
boundary but did not meet the 3.25 quality target. Record this as a usable
fallback/needs-improvement outcome, not a successful quality-target optimization.
No exact new metric, repeater count or updated weak-link inventory was supplied;
do not reuse the original five-link list as a current measurement.

- [x] User acceptance: manual source/parent selection, search, inspection, Apply
  and automatic updated-network visualization on a genuinely problematic radio.
- [x] Automated evidence: Discard, new-repeaters Apply, strict JSON, delivery
  recovery, close/restoration and full notebook execution remain recorded above.
- [ ] Separate human confirmation of the close/reopen comparison was not
  explicitly recorded in this conversation; do not claim it as user testimony.

The accepted manual workflow is complete for this increment. It does not mean
the entire Mesh/SDK migration or the radio-quality improvement is complete.

Remaining work reviewed against the migration inventory:

1. Evaluation/analysis wrappers and their server-produced outputs: path/network
   metrics, parent analysis and related specialized views. Audit existing modern
   endpoints before adding wrappers; keep domain calculations on the server.
2. Graph and Cell user examples/notebook acceptance, plus broader Mesh batch/
   retry and complete source-to-result examples. Reuse the established lifecycle,
   output-delivery and restoration contract rather than creating another flow.
3. Specialized legacy workflows: extension, installed topology/diagnosis,
   dependencies, reconfiguration/promotion, separate bulk link-replanning and
   baseline. Scope each from the inventory; preserve the original SDK separately.
4. Recovery hardening for running jobs after a kernel restart, current-version
   file recovery, temporary-storage garbage collection, and v2 packaging/example
   distribution. Existing pending-decision and same-control recovery work stays
   implemented; these are distinct remaining cases.

Directional/omni antenna tuning is unfinished planner functionality on a separate
track, not an unimplemented SDK wrapper. It may address remaining weak links,
but requires its own design/implementation and acceptance. No tuning, additional
planning or new migration step was authorized/executed by this documentation update.


### Teaching example and reusable notebook template - 2026-11-25

Rewrote e06 as a user-facing lesson: purpose/prerequisites, open, inspect,
propose/decide, finish/reopen. Each step explains expected output and practical
interpretation. Added domain/parameter tables, source-versus-parent selection,
upstream weak-link context, rejected-path interpretation and persistence checks.
Visible code is limited to installation/imports and the required SDK/control
calls; optional advanced configuration remains explicitly optional.

Added jupyter.open_example() as a prepared-project IO convenience using the
existing normal saved-project lifecycle. Workspace/address discovery moved out
of the notebook. No planner logic, data conversion, input changes, new planning
or changes to the user's applied result were performed. The existing project
folder name/identity is deliberately retained to protect saved-state matching.

Added examples_v2/notebooks/templates/example_template.ipynb and its authoring
README. The template is clearly marked as an authoring skeleton, not a runnable
example. It defines a teaching structure, expected outputs, essential calls,
optional advanced controls and close/reopen instructions. Planner-specific source
workflows must retain their own required public calls, rather than silently
using a prepared-project helper or one generic planning sequence.

A notebook inventory to discover missing SDK v2 workflows remains the next review;
no other notebooks were migrated by this change.

Verification: revised e06 passed the actual-notebook kernel acceptance test
(open/view/propose/discard/propose/apply/close via isolated server routes),
1 passed in 70.82 seconds. Both e06 and the authoring skeleton pass nbformat
validation. The skeleton is intentionally not a runnable project example.


### Notebook setup boundary corrected - 2026-11-25

SDK installation/updates and workspace/example preparation belong to the Python
bootstrap script run in the terminal. Removed the editable source-checkout pip
installation cell from e06. Its initial cell now only imports and displays the
installed cisei_planning_sdk_v2.__version__ in the selected kernel. The teaching
template and authoring instructions now enforce the same boundary: no notebook
package installation or hard-coded container checkout install path.

Reviewed examples/prepare_workspace.py and tests/jupyter/prepare_workspace.py;
they own the existing terminal setup workflow. No bootstrap scripts, package
publication or example-distribution endpoints were modified here. SDK v2
bootstrap/distribution integration remains a separate recorded migration item;
do not claim that the existing legacy bootstrap already distributes v2.
Notebook execution tests no longer substitute/skip an installation cell.
This change does not modify user inputs, saved solutions or planner behavior.

Verification: the full e06 notebook executed successfully in a real kernel
through the existing acceptance harness with the version-check cell intact and
no package-install substitution. Both notebook files pass nbformat validation.

### E06 example naming and authoring guidance

The user-facing notebook and prepared project now share the name
`v2_e06_mesh_replanning`. The prepared checkpoint is bound to the new project
path and uses the original example baseline. The existing local project stays
at its prior path for session recovery and is excluded from the example set.
The notebook skeleton was removed. E06 serves as a teaching reference, and
each example follows the workflow of its own task.

### Notebook error feedback

The Jupyter example helper configures error feedback when opening the project.
The notebook uses ordinary SDK calls. Replanning controls show a short
explanation and a recovery action where one is known. They keep the operation ID for
delivery recovery and distinguish a completed server failure from a delivery
failure. Use `CISEI_NOTEBOOK_DEBUG=1` for exception details. Python callers
continue to receive the SDK's exceptions and structured operation reports.


### Example 1 LTE planning

The v2 example starts from declared inputs and uses the Cell API for candidates,
metrics, solving, and evaluation. The network is delivered as `result.json`.
The notebook saves the threshold review separately as `evaluation.json`.
The link panel asks the active Cell planner for endpoint coordinates, effective
mount heights, and frequency. The Features notebook client owns the live
profile and map session. Setup, presentation, and error messages live in the
Jupyter integration. The original example remains available for SDK v1.

Kernel acceptance uses controlled Features responses. Live Features and browser
visual checks remain separate from this test.


### Cell sector orientation reset

The Cell API and SDK expose `project.cell.reset_sector_orientations()`.
The reset undoes applied sector rotations, rebuilds candidates with the current
settings, and delivers the updated placement TOML and planning checkpoint.
It leaves source inputs, the compiled scenario, and the raw Features cache in
place. Reset with no recorded rotations preserves the current solution.
The integration test covers reset after worker loss and recalculation from
cached features after reopening.


### Applied Cell placements go through compilation

The user selected compilation as the standard path for applying and removing
generated antenna orientations. Modern Cell Apply publishes the generated
`outputs/applied_antenna_placements.toml` and recompiles with it. Remove
deletes that file and recompiles with the original inputs. The complete
`outputs/antenna_placements.toml` remains the effective placement export.
Source declarations and supplied placements are preserved. The compiler records
the generated file hash, and operation delivery and restoration carry the file
with its associated compilation. The raw Features cache is retained.
