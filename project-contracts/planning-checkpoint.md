# Ongoing planning checkpoints v1

SDK v2 saves an ongoing project's accepted planning state at supported operation
boundaries. A checkpoint is JSON data, not a serialized Python process or pickle.
The server owns its construction and validation; the SDK transfers opaque files.

**Placement migration.** The [ordered working layers contract](antenna-placements.toml.md#ordered-working-layers)
supersedes the single-file placement behavior documented here. Existing
implementations still use the legacy paths. Numbered layers must survive
delivery and reopening without automatic promotion or restoration of deleted
files. The permanent baseline changes only through explicit input edits or
consolidation.

## Delivered files

| Project-relative path | Purpose |
| --- | --- |
| `outputs/planning/checkpoint.json` | Effective instances, exact candidates, costs, readiness and planner-specific state. |
| `outputs/antenna_placements.toml` | Complete effective installation, suitable for deliberate promotion to a later project's input. |
| `outputs/planning/antenna_placements.toml` | Automatic placement destination when the usual placement output has already been declared as a source input. Source inputs are never replaced. |
| `outputs/mesh_preparation.json` | Current Mesh stage report: expansion evidence, selected/used/removed infrastructure, steps, iterations and expanded/solution scenarios. |
| `result.json` | Full Graph/Cell/Mesh solved result; saved automatically by solve and Mesh pruning. |

The operation inventory names the actual files produced. Its requires list
pins the compiled scenario and prior raw-feature chunk versions needed for the
checkpoint. Feature and planning checkpoint pointers commit with that same
publication. The SDK commits local completion only after the entire file set is
verified and saved. No extra sync/save call is required.

## Checkpoint contents

The checkpoint has these required fields; nullable sections apply only when that
stage/planner has state to preserve:

| Field | Meaning |
| --- | --- |
| format, version | `cisei-planning-checkpoint`, integer 1. |
| inputs | project_id, input_revision and input_hash used by the active project. |
| compiled_sha256 | Exact compiled file identity underlying the active state. |
| planner | graph, cell or mesh. |
| boundary | candidates, cell_tuned, metrics_partial, metrics_complete, solution, mesh_pruned, mesh_repeaters or mesh_paused. |
| scenario | Effective concrete sites/devices/interfaces and profiles. Source instances/override recipes are not reapplied. |
| candidate_options | Nullable object with type (build or tune) and normalized request values. |
| candidates | Ordered src/dst/attrs records. Order is retained for metric batch offsets. |
| candidates_built | Boolean; an intentionally empty generated graph remains empty. |
| metrics | Completed src/dst/metric records with finite, nonnegative scalar costs. |
| execution | Nullable metric request history, metrics_ready and solution_hash. Supplied costs are stored in metrics. |
| batch | Nullable last successful bounded batch, next_offset, total_links and completion flag. |
| solution | Nullable saved result-graph node/edge attributes and solve options. Loading these records does not run the solver. |
| cell | Nullable primary technology and accumulated per-site rotation offsets. |
| mesh | Nullable execution controls, candidate readiness and pruned flag (absent means false for older checkpoints). The separate mesh_preparation file contains expansion evidence. |
| placements_file | Actual generated placement path used by this publication. |

Raw feature responses remain in [feature chunks](feature-checkpoint.md); they are
not duplicated in this checkpoint. Expanded per-edge metric-input dictionaries
are transient. Persisted scalar costs and readiness are enough to continue
supported metric batches and solving.

Cell pruning is represented by the effective scenario's actual interface list.
Omission from a placement file is never interpreted as removing an interface.
Tuning preview preserves current effective state, metrics and solution readiness.

Mesh checkpoints retain selected repeaters and expansion records, while the pole
inventory remains a separate project input. Restoring Mesh reloads that inventory
through the existing server input reader; it does not repeat RF search. Solved
and pruned graphs preserve their required interfaces, topology, scalar metrics,
solve options and Mesh provenance. A mesh_pruned boundary denotes a saved pruned
solution. If metrics are subsequently recomputed, the pruned flag remains true
while the boundary becomes metrics_partial/metrics_complete until solving again.
The server restores these states without pruning or solving again. Pole records
remain outside the checkpoint; selected repeater instances are part of its
expanded scenario.

## Operations and continuation

These mutation calls use operation identity and automatic file delivery:

- Graph/Cell/Mesh candidate generation.
- Graph/Cell/Mesh metric computation, including bounded batches and supplied costs.
- Cell sector tuning, including a preview that preserves current state.
- Mesh repeater addition.
- Graph/Cell/Mesh solve.
- Mesh unused-repeater pruning, including its retained-graph solve and complete result output.
- Explicit placement export (delivers its file; does not change the planning checkpoint).

`project.activate()` loads the compiled artifact and restores the latest matching
published planning checkpoint and raw cache. Its report includes
checkpoint_restored. Candidate construction, tuning, feature extraction,
repeater search and solving are not rerun to restore accepted state. Ordinary
constructors and validation still execute.

After activation, get_candidate_edges(), get_metrics() and get_solution()
inspect restored state. For bounded metrics, get_metrics().batch.next_offset
identifies the next batch; completed costs and request history remain intact.
An identical solve can reuse the saved full result. Changed solve parameters
start a new explicit solve over restored costs.

Changed inputs or a changed compiled-file identity start from the newly compiled
scenario rather than applying an old checkpoint. Changing the compiled artifact
under an already active project produces active_compiled_outdated; close and
activate again. This also covers a different compiler output for identical inputs.
Solve's parameter identity also includes the compiled hash, so that case cannot
silently reuse a result produced from a different compiled artifact.
Local source edits alone do not modify the saved server state.

## Failures and scope

Missing/corrupt checkpoint members block activation with
invalid_planning_checkpoint before exposing partially restored runtime objects.
Restoration reads immutable published versions, not an uncommitted mutable
checkpoint file. A saved result overwritten by an unpublished attempt is repaired
from the accepted checkpoint before it is exposed again.

Expected operation errors can publish safe current state and reusable features
with valid=false. Readiness remains explicit; an error is not permission to solve
incomplete metrics. If publication itself fails, the last published checkpoint
remains the restoration boundary. Failed local delivery stays pending and can be
retried with project.recover_operation(id) without repeating the algorithm.

Supported boundaries are completed calls and metric batches. An arbitrary
instruction in a running process is not a checkpoint. SDK v2 currently exposes
complete Mesh repeater addition followed by candidate generation; migration of
the legacy finite-round/background expansion APIs is separate work. No such
endpoint or capability is introduced by this contract.

Explicit close performs no downloads. [New-server restoration](project-restoration.md)
is implemented by step 6. [Explicit-close deletion](project-close.md) and its
receipt/inventory gates are implemented by step 7. Timeout preserves storage.

## Advanced Mesh continuation

Mesh checkpoints also save the batch base controls, retry configurations, current
profile position, completed study count and final solve threshold. The report's
`mesh_network.latest_network` describes the accepted network, including while a
batch is paused. No historical-round selector is required.

`proposal_state_file` references `outputs/mesh/proposal.json` when a decision record
exists. A pending proposal pins its separately published immutable proposal
artifact. Restore preserves the decision barrier; it does not rerun link search.
Apply/discard publications replace the decision pointer atomically. Source files
are not rewritten by these operations.

`attached_equipment` carries the validated device-associated inventory for
standalone viewers. Descriptive columns are retained. It is metadata, not an
additional radio graph or solver constraint; older checkpoints may omit it.
