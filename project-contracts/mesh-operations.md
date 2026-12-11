# Advanced Mesh operations

Defined 2026-11-24. **Server routes below are implemented in step 5.2.
Headless SDK v2 methods are implemented in step 5.3. Read-only HTML viewers are implemented in step 5.4 with visual acceptance
pending; optional Jupyter controls remain step 5.5.**
This contract covers batches, automatic retries, progress and link redesign.
It does not add a separate link-project planner: connecting one floating endpoint
to one fixed endpoint is an ordinary Mesh project.

## Current state and operation boundaries

The server owns one current accepted network for the project. Every continuation
starts there. The SDK sends no round number, historical checkpoint or selected
iteration. Normal viewers have no historical-round selector. After a batch, they
inspect its final completed state. Debugging uses one round per call.

A construction round studies one unconnected required interface and its eligible
parents. It may introduce repeaters that subsequent rounds can use, or record an
unsuccessful attempt. `max_rounds` bounds these node studies, including failed
ones; it is not a limit on feature requests, parent trials or inserted repeaters.
`max_repeaters` remains the per-link search limit.

Within a search profile, an unsuccessful source is marked as tried and excluded
from further selection until a successful connection updates the network. After
every successful connection, clear the entire tried-source set: all still-pending
required interfaces become eligible again because the connected equipment and
accepted repeaters may provide new upstream opportunities. This reset does not
advance `retry_profile` or change the search settings.

Select the next eligible source by its distance to its nearest eligible upstream
destination (with source ID as the tie-breaker), not by whether it has ever been
studied. Consequently, a failed source can be studied again before another
pending source receives its first study. The reset does not require that the
failed source's selected destinations have changed. Each repeated source study
consumes another round; `max_rounds=5` with five pending interfaces therefore
does not guarantee five distinct interfaces are studied. For example, failed A,
successful B, failed A again is three rounds over two distinct sources, all of
which may use `retry_profile=0`. Previously cached Features remain reusable;
eligibility for another study does not itself invalidate those measurements.

Completed unsuccessful target studies are remembered by their full effective
search configuration **and** the accepted-network snapshot they studied. Returning
to configuration A after trying configuration B restores A's exhausted sources
when the accepted network is unchanged; it does not repeat them simply because
A is now a configuration change. Effective defaults and explicit values compare
equally. Retry-profile numbering, round budgets, service URLs and timeouts do not
identify a search configuration. Changing to an untried configuration permits new
studies. A successful connection changes the network snapshot, preserving the
existing reset behavior across all configurations.

Each saved step carries its effective options, source, outcome, base iteration,
and `study_network_key`, a fingerprint of accepted equipment and planned
connections. These records survive batch delivery, worker restoration and kernel
restart. Older steps with sufficient snapshot/configuration provenance are
recovered from their saved base iteration. Incomplete/aborted studies are not
recorded as exhausted; their safely saved Features may still be reused. Missing
historical provenance must not be interpreted as proof that a source was tested.
No search ordering, path selection or connection acceptance algorithm changes.

Only one planning operation may run at a time. A viable redesign proposal adds a
second barrier: after its search finishes, no further planning changes may occur
until it is applied or discarded. There is no branch/rollback workflow.

## Implemented headless SDK surface

These methods belong to `project.mesh`, independently of notebook tools.

| Method | Contract |
| --- | --- |
| `search_options()` | Read server-owned parameter definitions, project defaults and the effective current configuration. |
| `path_options(node_id=None)` | Read eligible non-backbone source interfaces, or compatible parent interfaces for the selected source, from the current network. Both connected and unconnected sources may be eligible. |
| `add_repeaters(max_rounds=None, retry_configs=None, wait=True, on_progress=None, **options)` | Extend the existing method with background execution and automatic retries. A positive round limit bounds the batch; `None` preserves execution until completion/exhaustion. Continue the latest state; do not accept a round/checkpoint selector. |
| `get_operation(operation_id)` | Inspect progress or collect a completed Mesh operation. Complete output delivery before returning its final report. |
| `wait_operation(operation_id, on_progress=None, poll_interval=1.0, timeout=None)` | Poll without notebook dependencies; deliver completed artifacts and return the final report. A client wait timeout does not cancel server work. |
| `propose_link(node_id, parent_id, wait=True, on_progress=None, **options)` | Evaluate a redesign of the chosen interface toward the chosen eligible parent. Save a separate proposal; do not modify the accepted network. |
| `get_proposal()` | Read the current proposal state and ensure its announced artifacts are saved locally. Support reconnecting without rebuilding UI-only state. |
| `apply_proposal(proposal_id)` | Insert the already computed pending link into the current network and deliver the updated accepted state. Do not repeat link search. |
| `discard_proposal(proposal_id)` | Clear the pending decision, preserve the accepted network and deliver the decision record. |

`geo_base_url` remains an optional execution argument for feature-backed calls;
when omitted, the server resolves its configured service location. `options` are
the documented search controls below, not arbitrary local file paths or inline
pole inventories. Inputs come from the server project folder.

The existing unlimited `add_repeaters(geo_base_url=..., **options)` call remains
supported. Continuation from current state must be consistent for
both forms; it must not silently replace the current network with a fresh search
from original inputs. Explicit restart/reset is outside this increment.

`wait=True` returns the final operation report only after automatic local output
delivery. `wait=False` returns a scheduling acknowledgement with `operation_id`
and `state="running"`; it does not claim planning or local saving has completed.
`on_progress` receives ordinary data dictionaries and never imports Jupyter.

The existing `project.recover_operation(operation_id)` remains the common lost-
response/save-failure recovery path. Mesh polling wraps that lifecycle rather
than introducing a second receipt or download mechanism.

`proposal_id` identifies the saved link being approved, not a network round.
It is returned by the server and retained by a control, script or agent. Requiring
it prevents an old Apply/Discard action from deciding a different later proposal.
The user does not select or transmit network versions.

## Implemented HTTP surface

Let `P` mean `/projects/{project_id}`. Worker routes use the existing authenticated
`/{user_id}` prefix with `X-Token` and `X-Project-Token`. Storage-only routes use
`X-Project-Token`. Mutation requests use the existing `X-Operation-ID` mechanism.
All file names/download references are project-relative; no server OS path is
exposed.

| Method and route | Scope | Request and response |
| --- | --- | --- |
| `GET P/mesh/search-options` | Worker | Definitions/defaults/effective settings; no planning. |
| `GET P/mesh/path-options?node_id=...` | Worker | Eligible sources or parents; no feature search or network changes. |
| `POST P/mesh/expansions` | Worker | `{max_rounds, retry_configs, options, geo_base_url}`. Return HTTP 202 with `operation_id`, `state="running"` and `status_path`. |
| `GET P/operations/{operation_id}` | Storage | **Existing route**, extended for bounded progress and background completion. Return running/completed/failed state. A completed publication carries its existing `outputs` inventory. |
| `POST P/mesh/proposals` | Worker | `{node_id, parent_id, options, geo_base_url}`. Schedule search with HTTP 202 and the same operation-status protocol. |
| `GET P/mesh/proposal` | Storage | Current proposal/decision metadata and its artifact inventory; no reexecution. |
| `POST P/mesh/proposals/{proposal_id}/apply` | Worker | Apply the pending saved proposal, returning a report and normal `outputs`. |
| `POST P/mesh/proposals/{proposal_id}/discard` | Storage | Clear the decision, returning a report and normal `outputs`; do not require an active planner merely to discard it. |

The worker mutation adapters must preserve project freshness, ownership and
single-operation rules. Storage-side discard and input/build barriers must use
the same durable pending-proposal state, not just a worker-memory flag.

The existing `GET P/status` must announce running-operation and pending-proposal
state and list the implemented operations/prerequisites. Readiness must come from
the actual guards. Step 5.2 advertises these server routes; this does not imply SDK wrappers exist.

The legacy `/planning/scenarios/{id}/mesh/expansions`, progress, path-options and
apply-path routes are implementation reuse/reference points, not substitutes for
these project-bound authentication, persistence and delivery guarantees.

## Search parameters and UI configuration

The shared server option definitions remain authoritative. The following values
describe the current definitions to reuse, rather than a second validator in SDK
or UI code:

| Parameter | Default | Accepted values / units |
| --- | --- | --- |
| `max_repeaters` | 5 | Integer 0–20 per link search. |
| `max_candidates` | 5 | Integer 1–50 candidate paths. |
| `segment_threshold` | 2.0 | Quality target per segment; finite value >= 1. |
| `hard_limit` | unset | Explicit finite fallback ceiling >= target; without it the target is the acceptance boundary. |
| `search_heuristic` | `sector_band` | `sector_band` or `dual_cone`. |
| `search_midpoint` | true | Boolean. |
| `assume_symmetric_features` | false | Boolean. |
| `parent_candidates` | 3 | Integer 1–20; automatic parent selection in network expansion. |
| `corridor_m` | 1500.0 | Finite nonnegative metres. |
| `final_degree` | 3 | Integer 1–50; final candidate generation, not the local path's repeater count. |
| `sector_count` | 6 | Positive integer angular-sector count. |
| `sector_poles` | 3 | Positive integer selected-pole budget per active sector. |
| `sector_bands` | 3 | Positive integer radial distribution bands; does not multiply the pole budget. |
| `sector_exclusions` | [] | Unique zero-based sector indices; must leave an active sector. |
| `radius_min`, `radius_max` | 1, 5 | Kilometres; min >= 0, max > 0, min <= max. |
| `radius_percent` | 0.5 | Nonnegative fraction of link length. |
| `radius_increment` | 0.5 | Positive radius increment in kilometres. |
| `radius_poles` | 10 | Positive integer target count for adaptive radius expansion. |
| `cone_angle`, `cone_poles` | 0, 10 | Optional strategy angle in degrees (0–180) and positive integer pole count. |

Expose field type, help, units, bounds/choices, applicability and resolved value
through `search_options()`. Show common controls first and advanced controls on
demand. Explicit node/parent selection makes automatic parent selection controls
inapplicable to that proposal; the server must explain/reject inapplicable
overrides rather than silently promise an effect.

Initial settings resolve as call overrides > `[mesh.network]` > `[mesh]` > server
defaults. The server records the effective configuration at each operation.
Continuation restores the latest saved configuration/retry position; explicit
new overrides replace future settings at the next operation boundary. No client
checkpoint reconstruction is required.

The UI retains local configuration and provides `change_config(**values)`. It
updates existing controls and defaults for the next request without rebuilding
the UI or starting work. A running request and an existing proposal keep their
original parameter snapshot. Configuration changes do not bypass a pending
decision. No search/configuration state needed by server continuation may exist
only in the UI.

Step 5 controls submit public request parameters; they require no new mandatory
configuration file. Users may edit the existing project TOML for persistent
project defaults and follow the ordinary sync/build/activation lifecycle. Tools
that later author additional input files must first define their public formats.

## Automatic retries

`retry_configs` is an ordered list of search override dictionaries. It is a
server-executed plan, not a notebook loop:

```python
report = project.mesh.add_repeaters(
    max_rounds=4,
    max_repeaters=5,
    retry_configs=[
        {"max_repeaters": 8, "max_candidates": 12},
        {"corridor_m": 3000, "search_heuristic": "dual_cone"},
    ],
)
```

Each retry entry overlays the batch's base settings independently; entries are
not cumulative. After the normal pass, use the first retry profile for required
interfaces still missing the quality target, then the next profile as necessary. Accepted
repeaters/connections remain available to later studies. A newly accepted
repeater may enable another previously unsuccessful interface, as in the
existing algorithm.

The round budget covers the entire batch, including automatic retry attempts.
Stop target searches when all required interfaces meet the target, the budget is reached or the
configured attempts are exhausted. Save enough retry position/attempt state to
continue the next batch without repeatedly restarting exhausted attempts. A
new expansion call can retry disconnected nodes and connections above the
quality target. Connections already meeting the target are retained.

Report the effective profile used for each attempted node and summarize what
connected or remained unconnected. Automatic retries do not create pending
approval proposals. A manual redesign is a separate operation below.

If a retry's higher `segment_threshold` accepts edges above the ordinary final
solve threshold, report that explicitly as a warning. Do not silently change
the global solve policy. Final candidate/metric/solve calls remain explicit and
their requested eligibility limit still applies.

## Separate link proposal and decision

1. Use the latest accepted network as the baseline, including any previously
   solved/pruned topology. The server constructs that baseline; a panel must not
   assemble or upload a replacement checkpoint. Source and parent selection use
   concrete interface IDs to avoid ambiguous multi-device sites.
2. Run link planning with the requested parameters. Save its proposed path,
   repeaters, costs, search evidence and effective settings separately from the
   accepted network. Deliver those artifacts before returning a final proposal
   report to the caller.
3. A viable proposal enters `awaiting_decision`. Only one may be pending. Block
   further expansion/retry, candidate generation, metric/solve/pruning, another
   proposal, input sync and compilation until Apply or Discard. Read-only status,
   artifact viewing, feature-profile retrieval, progress/recovery and validation
   remain available. The server enforces this for direct clients as well as UI.
4. Apply inserts the computed link and its proposed equipment into the current
   network, preserving unrelated required connections and site/device/interface
   identities. It performs no second search or automatic global optimization.
   Update derived state consistently; invalidate candidates/metrics/results where
   they no longer describe the new network. The latest-state report/checkpoint
   must immediately describe the applied network, not the old construction
   snapshot or a stale `result.json`.
5. Discard clears the pending decision without changing the accepted network.
   Keep a delivered decision record. Unsuccessful searches with no feasible
   proposal report their outcome but do not leave a blocking decision.

Approval/discard operation identity prevents duplicate application after a lost
reply. The pending lock prevents intervening network changes, so no round
selector or UI-managed proposal-version workflow is introduced.

Explicit close retains its existing no-download behavior: it may delete server
storage only after the pending proposal, current network and recovery metadata
have been delivered. Reopening/restoration must restore a pending decision too;
it must never silently approve, discard or rerun its search. An interrupted
running search is different from a completed proposal awaiting approval.

## Generated artifacts and automatic delivery

These paths define the proposed advanced layout; existing core files keep their
current names. Public file contents must remain inspectable without a UI.

| Project-relative artifact | Contents / update boundary |
| --- | --- |
| `outputs/mesh_preparation.json` | Existing Mesh report, extended as the authoritative latest Mesh state: current topology, connected/unconnected interfaces, repeaters, effective search/retry settings and outcome. Update after a batch or applied redesign. Its historical name does not restrict it to initial preparation. |
| `outputs/planning/checkpoint.json` | Existing restart/continuation state, extended for paused batches, retry position and pending-proposal reference. |
| `outputs/features/index.json` and referenced chunks | Existing incremental raw cache; include safe completed measurements from unsuccessful operations. |
| Placement output path in `outputs` | Existing effective installation of the accepted network; proposal placements do not replace it before approval. |
| `result.json` | Existing solved/pruned result. Do not relabel an older result as current after expansion or redesign invalidates it. |
| `outputs/mesh/proposals/{proposal_id}/proposal.json` | Separate immutable proposal: proposed link/result and search graph/evidence, effective parameters, source/parent interface IDs, proposed equipment/placements and attachment information required by the server. Do not embed the complete pole inventory. |
| `outputs/mesh/proposal.json` | Current decision record: `state` (`none`, `awaiting_decision`, `applied`, `discarded` or `unavailable`), `proposal_id`, relative `artifact` reference when present and originating/decision operation IDs. This is the current pointer, not a history selector. |

The proposal report contains `valid`, `stage`, `issues`, `proposal_id`,
`proposal_state`, `can_apply`, source/parent IDs and the effective configuration.
The proposal artifact also contains the computed link result and candidate/search
evidence. The server, not the client, creates executable application state from
these records. Source inputs are not rewritten by proposal creation or approval.

All generated files are saved by the server first and announced through the
existing immutable `outputs` inventory. The SDK streams/verifies/atomically saves
them using `output_delivery`. Completion means both the server publication and
its local delivery succeeded; failed delivery is recoverable without repeating
search, application or discard.

Delivery occurs at the end of the requested batch/operation, not on every progress
poll. The latest files describe the last completed state of that batch. A batch
may contain several internal rounds; this contract does not require separate
user-visible artifacts or a client refresh after each internal round. Existing
construction evidence may remain in reports for algorithm compatibility, but no
normal UI or mutation may select an older snapshot from it.

Future server-per-round crash checkpoints may improve resilience, but are not a
claim that each internal round is delivered live. Debugging with `max_rounds=1`
provides a completed publication and local save after each inspected round.

## Polling, failures and recovery

Use existing operation identity, relative download paths and authentication.
Extend operation status with bounded progress such as phase, elapsed time,
attempted/connected/unconnected counts, source/parent and active retry profile.
Progress is metadata, not a mutable network snapshot or completion receipt.

Malformed options fail before execution. Expected unsuccessful searches return
structured reports; failure to connect a node is not a Python traceback.
Technical failures are sanitized separately. Preserve the last published accepted
network and safe reusable features. Do not publish a partially applied proposal.

A client disconnection does not cancel a server job or delete project storage.
Worker loss must be detected as interrupted work, not success and not an
automatically replayed search. Continue only from a saved completed boundary
through an explicit new call. Interrupted operation reservations must be
reconciled rather than leaving a project permanently busy.

When output delivery is pending, controls must not present the local files as the
new current state. Recover/complete delivery first. A viewer may still display
the last locally saved state read-only with clear status; it cannot initiate
redesign from an old snapshot. Opening a completed latest-state view adds no
whole-folder sync, close-time download or per-scroll file transfer.

## Optional UI tools

The agreed tools are a latest-network viewer, expansion/retry controls and a
link-redesign panel. Proposal inspection reuses viewer functionality. HTML
generation is independent of Jupyter; notebook controls require an explicit
separate import. They wrap exactly the public SDK calls above.

A panel's `change_config()` affects future requests only. The server remains the
authority for current network, active operation and pending proposal. Saved HTML
exports are read-only presentation artifacts, not resumable planning state.

## Implementation and acceptance split

- **5.1:** This contract, the UI responsibility contract and migration/TODO links.
- **5.2:** Server adapters, durable jobs/progress, latest-state batch/retry
  continuation, proposal persistence and decision barriers, atomic apply/discard,
  interrupted-job reconciliation and restoration of pending decisions.
- **5.3:** Headless SDK calls/polling and reuse of automatic output delivery;
  successful final returns require locally saved artifacts.
- **5.4:** Local latest-network/proposal viewers and artifact readers.
- **5.5:** Explicit Jupyter imports and controls with reusable local configuration.
- **5.6:** Direct API/SDK and UI integration, state blocking, failure/recovery and
  reopening checks. Broader source-example/notebook acceptance is step 6/6.

See [core Mesh planning](mesh-network.md), [output delivery](operation-outputs.md),
[checkpoints](planning-checkpoint.md), [status](project-status.md),
[restoration](project-restoration.md) and [close](project-close.md).

## Server execution and recovery (step 5.2)

HTTP 202 acknowledges scheduling, not successful completion. Poll the existing
operation endpoint: running progress is in `data.report`; completed publications
carry the normal output inventory. Clients must download/verify that inventory
before reporting local completion. Duplicate operation IDs reuse their original
publication rather than starting another search.

Background jobs hold an OS file lock for their lifetime. If a worker disappears,
operation inspection marks its abandoned job as interrupted without rerunning it.
The last committed network remains the continuation point. Completed operations
publish safe reusable feature records; an abrupt worker termination may lose
unpublished feature records and unfinished rounds. No durable per-feature write
or automatic replay is promised.

Proposal decisions are read from committed publications, not mutable working
files. Apply reconstructs the saved candidate graph without another link search
or solve. Failed decision publication retains the pending barrier and accepted
network. Restoring a closed project preserves paused retry position, the saved
proposal and its decision state. Recalculating metrics invalidates solution
readiness while retaining the accepted topology for subsequent redesign.

## Headless SDK usage (step 5.3)

After the normal `sync()` → `validate()` → `build()` → `activate()` sequence:

```python
controls = project.mesh.search_options()
report = project.mesh.add_repeaters(
    max_rounds=10,
    retry_configs=[{"max_repeaters": 8}],
    on_progress=lambda progress: print(progress),
)
# The server continues from its latest accepted state. Local output files are
# saved before this returns a final report. Inspect report["valid"] for success.
```

`max_rounds=None` runs until completion/exhaustion. Retry profiles are server
controls, not SDK retry loops. Search fields are validated by the service.
The SDK sends no historical checkpoint, round selector or inline pole inventory.

```python
ack = project.mesh.add_repeaters(max_rounds=1, wait=False)
operation_id = ack["operation_id"]
# Scheduling is not success and does not mark the local receipt complete.
report = project.mesh.wait_operation(operation_id, poll_interval=0.5, timeout=60)
```

`get_operation()` and `wait_operation()` use the existing storage-scoped recovery
mechanism. They deliver final outputs through the same receipt/download path as
other project calls. A failed operation returns its structured report; a local
save or lost-response failure raises `OutputDeliveryError` with `operation_id`.
Recover by that ID without issuing another planning request.
`OperationWaitTimeout`, exported from the package, also carries `operation_id`.
Its timeout is checked between polls; individual HTTP calls retain the client's
configured transport timeout. It never cancels server execution. Progress
callbacks receive running-state dictionaries including `operation_id`; callback
exceptions propagate without cancelling the remote job. No Jupyter is imported.

```python
parents = project.mesh.path_options(node_id="site:device:interface")
proposal = project.mesh.propose_link(
    "site:device:interface", "parent:device:interface", max_repeaters=8,
)
if proposal["valid"] and proposal["can_apply"]:
    # Inspect local proposal artifacts and decide explicitly.
    state = project.mesh.get_proposal()
    project.mesh.apply_proposal(proposal["proposal_id"])
    # Alternatively: project.mesh.discard_proposal(proposal["proposal_id"])
```

`get_proposal()` saves the announced proposal and decision artifacts, including
after reconnect/restoration. Its `publication_operation_id` identifies the
current project's publication for delivery recovery; it may differ from the
original proposal ID after restoration. Inspection and discard do not start a
worker. Apply requires the active project and delivers the updated accepted
network. A UI is never required for these operations.

Scheduling prerequisite rejections (for example, a project that has not been
activated) use HTTP 409 with a structured `detail.code`. The SDK surfaces definite
rejections as HTTP errors and closes that local request receipt. It does not
report them as an ambiguous lost response. A scheduled job's domain failures
remain structured operation reports collected through polling.

Read-only viewer imports and local artifact layouts are documented in
[local HTML viewers](local-viewers.md).

## Agreed manual replanning control design

Implemented Jupyter control design:

- Active controls belong to the separately imported Jupyter layer. HTML remains
  a read-only viewer without planning calls or project-file saving.
- Searchable source-interface and eligible-parent selectors. Parents are ordered
  by increasing saved rank and display it; the user chooses manually.
- Visible settings: maximum repeaters, maximum segment metric, corridor width
  in metres, sector count and poles per sector. Initialize from server-reported
  effective configuration rather than duplicating defaults.
- Display eligible-sector count after exclusions and its pole budget, e.g.
  4 active sectors × 3 poles = up to 12 candidate poles per expansion. This is
  a search-budget indicator, not a duration prediction or whole-run limit.
- Sector bands distribute the selected poles; they do not multiply the budget.
  Keep algorithm, exclusions/bands, radius controls, candidate-path count,
  midpoint search and symmetry available through change_config(). Show all
  effective settings in a collapsed summary.
- Configuration changes alone do not run a search. Propose captures the selected
  node, parent and parameter snapshot. Inspect only the proposed connection and
  its repeaters/metrics, then Apply or Discard through the Jupyter control.
  Whole-network inspection is optional afterward.

Prerequisite: expose the missing internal pole-search controls and their
validation/descriptions through the modern API, preserve existing defaults and
keep actual engine use consistent with reported effective settings. Clarify
max_candidates as candidate paths, distinct from candidate poles. The unused
dual_cone bug remains suspected, not diagnosed or authorized for an algorithm
change by this design agreement. The separate Jupyter control is implemented as
`cisei_planning_sdk_v2.jupyter.LinkReplanningControl`.

### Quality target, retries and fallback acceptance

The quality target drives improvement searches. Accepting a path above that
target requires a separately and explicitly configured finite hard acceptance
limit, greater than or equal to the target. Without an explicit hard limit,
the target remains the acceptance boundary; the server must not infer or
silently increase a limit.

Prefer a path meeting the target. After the configured search budget is
exhausted, preserve the best usable fallback within the explicit hard limit
and report it as connected but needing improvement, identifying segments above
the target. Missing or nonfinite metrics never qualify for fallback acceptance.
Final solving, pruning, checkpoint restoration and result delivery must preserve
this distinction rather than silently remove the fallback using the target.


Configure the server-side policy in scenario.toml, or override it through the
existing Mesh operation options:

```toml
[mesh]
segment_threshold = 3.25
hard_limit = 5.5 # Explicit permission, not an antenna improvement prediction.
```

```python
project.mesh.add_repeaters(
    max_rounds=None,
    retry_configs=[{"max_repeaters": 4, "corridor_m": 2500}],
)
```

All configured retry profiles search against their quality target before the
fallback phase. A bounded batch can pause before retries finish; no fallback is
accepted during that pause. After retries are exhausted, the server selects
usable saved paths within the explicit hard limit, preferring compliant paths
and then accumulated rank. A worse later attempt does not erase an earlier
better fallback. Fallback acceptance makes no new feature requests and does not
consume search rounds; its saved steps have kind `fallback_acceptance`.

`mesh_network.quality` reports `target`, `hard_limit`, `needs_improvement`,
`segments_above_target` and `disconnected`. Affected required interfaces include
those whose upstream path traverses a weak segment. Later expansion calls
reconsider weak connections, not just disconnected interfaces; manual proposals
remain available too. The final solve defaults to the acceptance ceiling, and
an explicit solve limit cannot exceed a configured hard limit. A caller may
explicitly request a stricter solve limit, which can disconnect weak links.
Checkpoints and results preserve the effective options and quality report.

This does not tune antennas or change radios. Those changes require new metrics.
No saved e06 files or historical thresholds are modified by this policy.


## Jupyter manual replanning usage

Install SDK v2 with the optional `jupyter` extra. The core SDK and HTML viewer
imports do not require this extra.

```python
from cisei_planning_sdk_v2.jupyter import LinkReplanningControl
control = LinkReplanningControl(project, geo_base_url="http://features:8080")
control
```

Use the selectors or `control.select(node_id, parent_id)`. `change_config(**values)`
updates only the next request; authoritative validation runs on the server when
Propose is called. `propose()`, `apply()`, `discard()` and `recover()` are the same
public control actions used by the buttons, wrapping ordinary public SDK calls.
The notebook control does not compute metrics, choose parents or rebuild graphs.

The proposed-link viewer reads the verified delivered proposal's single link
study, not its full candidate network. It reports whether the quality target was
met. Apply saves delivered current-state artifacts before displaying the latest
network. Discard leaves accepted topology unchanged. Interrupted delivery uses
the saved operation ID, and existing pending proposals are displayed on reopening.
A running kernel displays progress; it may remain busy until the request finishes.

The e06 notebook starts from the converted prepared project. It offers a cached
direct connection for a first Propose/Discard check; other choices may fetch new
features. `open_saved_project` is a notebook convenience around normal open,
sync, restore and activate calls, with readable progress and an explicit Ready
summary. It does not perform migration or silently recreate missing remote IDs.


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

### Independent link inspection in the notebook control

`LinkInspectionAndReplanningControl(project, geo_base_url=...)` combines the
existing Features notebook inspector with manual Mesh proposals. The old
`LinkReplanningControl` name remains a compatibility alias. Select complete source
and upstream interface entries, then expand **Inspect selected link** and click
**Inspect**. Inspection uses that pair independently of Propose/Apply/Discard;
selection alone does not contact Features or start a search. Profiles, maps,
buildings and raw Features reuse the existing inspector and caller-specified
Features endpoint. Inspect may perform remote geographic processing; it does not
promise reuse of the Networking metric cache. Release Features closes its session.

`project.mesh.inspect_link(src, dst)` calls `GET P/mesh/link` to resolve the
eligible pair's coordinates, mount heights and frequency from the latest accepted
Mesh network. It does not require a candidate edge or create a proposal, compute
planning metrics, insert repeaters or alter the network. Standard project guards
and source/parent eligibility apply. The notebook requires Features notebook tools
and working Jupyter widgets. After updating SDK source, reload the kernel and
reopen the project before recreating the control; do not rerun construction merely
to display it.

The source/parent fields show a persistent confirmation of the exact accepted
interface pair. Parent input accepts either a suggested rank-labelled entry or
its exact interface ID. Partial/unknown IDs invalidate the pair immediately,
show an actionable explanation, and disable both Inspect and Propose. Changing
the source clears stale parent eligibility; inspection and proposing always use
the same validated pair. Selecting a pair alone performs no Features processing.

### SDK service context

SDK v2 service defaults are described in [the shared context guide](../client_sdk_v2/docs/context.md). Construction and proposal job bodies accept optional `geo_timeout` (positive finite seconds; default 120), alongside `geo_base_url`. These are connection settings, not search options. The SDK fills omitted connection arguments from the project client context. Notebook inspection uses that same context; explicit arguments still override it. No search algorithm or failed-node reset behavior changes.

### Preflight hub status

`GET /status` on the Networking hub returns `{status: "running", service:
"networking", version: ...}` without authentication, registration or worker
creation. SDK v2 `service_status()` probes Networking and Features from the
caller using context defaults. `show_service_status()` renders the report in
notebooks. These are hub availability checks, not planning/registration tests or
proof of Networking-to-Features access. Each request defaults to five seconds;
explicit endpoints and timeout override defaults. e06 displays this check
immediately after context configuration and before project opening.

### Indexed immutable file descriptors

The server publication journal stores compact inventory and descriptor indexes
in the same transaction as each publication/checkpoint pointer. Lookups retain
exact operation/path identity; version searches use indexed path/hash/sequence.
Prior dependencies must still match an actually published descriptor, and saved
file bytes retain existing size/hash verification. Legacy journals backfill
indexes from their immutable publication inventories without rebuilding Features
or deleting operation reports. Full-response recovery remains available.
Reconciliation skips reservations that already have a committed publication;
unpublished running jobs retain existing status/lease recovery. Features storage,
planning decisions and per-configuration study history do not change.

### Reuse construction link costs in final Mesh metrics

Mesh construction persists `mesh_network.construction_metrics`, containing costs
for evaluated RF links with endpoint IDs, input identity, original Features
orientation, bidirectional/symmetry policy, source (when known), and accepted-path
priority. The identity binds endpoint positions, frequency, power, effective
antenna inputs and the resolved metric definition. Routing ranks, search corridor,
round limits and endpoint ordering do not change a physical link's cost identity.
Newer local link reports also retain evaluated-cost records in `mesh_search`.
Accepted paths take precedence over speculative trials for the same edge.

Final Mesh `compute_metrics` reuses matching construction costs, independent of
candidate orientation. Only unmatched candidate links are evaluated from Features.
Batch offsets still cover the complete original candidate list. Responses expose
`metric_reuse: {reused_construction, evaluated}` for that batch; saved checkpoints
and `get_metrics` preserve the latest summary. Explicit supplied edge_metrics
remain authoritative. Changing radio/antenna/metric inputs, bidirectional policy,
symmetry policy, a known Features source, feature group or explicit named cache
can prevent reuse. These rules apply to Mesh; Graph/Cell behavior is unchanged.

Older projects recover selected-path costs from original saved study results and
matching scenario/radio inputs, not from subsequently recomputed final metrics.
Multi-iteration snapshots can also preserve initial accepted direct connections.
Records without sufficient endpoint/configuration evidence are not inferred from
final costs. Legacy source and raw Features orientation may be unavailable; unknown orientation is reported as null rather than inferred from routing direction. Arbitrary Python metric
callables have no stable persistent identity and are not reused this way.

The e06 notebook keeps `preserve_existing=True` when building final candidates.
This retains accepted construction links as eligible options in addition to
rule-generated candidates; it does not mark them fixed or change the solver or
degree algorithms. With False, rebuilding candidates can deliberately omit old
links, so metric reuse alone does not guarantee construction connectivity.

### Unsuccessful searches after final execution

An additional repeater search that accepts no connection must preserve existing
Mesh candidates, scalar metrics, preferred/secondary parent solution, pruning
state and result provenance. This applies even when it performs failed studies
or uses different search settings. Persist the new failed-study history and retry
position independently; search parameters do not retroactively replace the
parameters of an unchanged accepted solution. Reopening restores the completed
execution and its evaluation readiness without repeating final planning. When a
search actually accepts a connection, final execution is invalidated as before.
