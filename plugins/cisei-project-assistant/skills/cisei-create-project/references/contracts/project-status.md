# Project status and available operations

`project.status()` inspects state without syncing, compiling or planning:

| Endpoint | Scope |
| --- | --- |
| GET /projects/{project_id}/status | Saved storage, using X-Project-Token. No worker is started. |
| GET /{user_id}/projects/{project_id}/status | Adds the session's active runtime state, using X-Token and X-Project-Token. |

SDK status uses storage scope before it has a session, and worker scope when
already connected. It does not create a worker just to inspect files.
Use status(include_runtime=False) to request storage scope even with a connected
or expired session.

The response data includes:

| Field | Meaning |
| --- | --- |
| scope | storage or worker. |
| project_id, input_revision, input_hash | Current synchronized identity. |
| compiled_sha256 | Current registered compiled identity, or null. |
| saved_boundary | Last applicable saved planning boundary, compiled, inputs or empty. |
| stored | Whether compilation/cache are registered, and the saved planning summary. |
| active | null when runtime was not inspected; otherwise whether this project owns the active slot. |
| active_project_id | Present in worker scope; identifies the occupied slot, if any. |
| current | Worker planning summary, or null when not loaded or an operation is running. |
| operation_running | Worker scope: a running mutation prevents safe inspection of intermediate objects. |
| operations | Implemented calls, their HTTP method/path/scope, ready flag and requires list. |
| unsupported | Known planner capabilities not yet migrated; these are not callable endpoints. |

Each requires entry contains code and message. An empty list means the known
prerequisites are satisfied. It does not guarantee that future request parameters,
file validation, external features or planning itself will succeed. Read-only
result retrieval also lists checks_on_call: file presence alone does not prove
the requested planner, input identity or parameter hash matches.

Worker entries use the usual session prefix. Candidate planner selection is
shown in parameters; it belongs in the POST body for construction and the GET
query for inspection. Cell tuning identifies the current primary technology.

Examples of dependency codes are project_not_active, mesh_repeaters_required,
candidate_graph_missing, candidate_planner_mismatch, cell_candidates_required, mesh_candidates_required,
metrics_missing, metrics_incomplete and solution_missing. Changing synchronized
or compiled identity produces the same outdated-state rules enforced by calls.

The status implementation shares the actual planner guard functions. It does
not run blocked prerequisite stages or invent a second planning workflow. A
running worker operation is reported as project_busy without reading partially
mutated planners. Use the operation recovery endpoint to inspect that execution.

Storage can have a complete saved solution while worker calls are blocked until
activation. Conversely, an earlier result can remain retrievable while current
metrics are incomplete. These are separate facts, not one linear stage counter.

Mesh execution cards now include metrics, solve, result retrieval and
remove_unused_repeaters. Pruning requires the current Mesh solution; its saved
boundary is mesh_pruned. Background batches and path-improvement proposals remain pending under the
[step 5.1 specification](mesh-operations.md). A separate link-project API is not
planned: a two-endpoint project uses ordinary Mesh. The current unsupported
status text still needs the corresponding implementation cleanup.

## Advanced Mesh status

`pending_proposal` reports the committed proposal decision state. Operation cards
include expansion, proposal search, apply/discard, proposal inspection and search/
path options. Pending decisions block input synchronization, compilation and
planning changes while allowing read-only inspection. Running Mesh jobs block
other mutations. Abandoned background jobs are reconciled as interrupted rather
than automatically restarted. Advanced SDK/UI wrappers remain separate work.
