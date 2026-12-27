# Operation output files v1

Defined 2026-11-23. The common transport layer is implemented: immutable file
publication, authenticated downloads, finished-publication recovery and the SDK
receiver. Compilation now uses durable execution reservations and publishes its
compiled file; SDK build saves it automatically before returning. Graph/Cell/Mesh
metrics and Mesh repeater calls also deliver incremental raw-feature checkpoints.
Candidate generation, Cell tuning, Graph/Cell/Mesh solve, Mesh pruning and placement export now
deliver their outputs too; [planning checkpoints](planning-checkpoint.md) define
ongoing continuation. [Fresh-server restoration](project-restoration.md) is
implemented; explicit-close deletion uses the [close contract](project-close.md).
It applies to server-generated files, including
compiled scenarios, results, placements, feature-cache updates and checkpoints.

The server saves files and identifies their exact versions in the operation
response. The SDK automatically downloads only missing/changed versions, verifies
and saves them, then returns the operation report. Users make one call and have
no separate sync/save step to remember. Input files remain client-owned.

**Placement migration.** The [ordered working layers contract](antenna-placements.toml.md#ordered-working-layers)
supersedes the single-file placement behavior documented here. Existing
implementations still use the legacy paths. Numbered layers must survive
delivery and reopening without automatic promotion or restoration of deleted
files. The permanent baseline changes only through explicit input edits or
consolidation.

## Paths and ownership

Output `path` is relative to the project directory containing scenario.toml,
not relative to the server filesystem or the surrounding workspace. For example:

```text
API path:          outputs/antenna_placements.toml
Local destination: <Project.path>/outputs/antenna_placements.toml
```

The server maps this path inside its own project storage. Its absolute directory,
temporary root, drive letters and internal snapshot paths are never returned.
The two project roots are associated by project_id; they are not a shared mount.
The SDK must download the file over HTTP, not open the API path as a server file.

Paths must be canonical, portable relative POSIX paths. Reject absolute paths,
drive/UNC prefixes, backslashes, empty/dot/parent components, reserved Windows
names, colon characters, trailing dots/spaces and paths escaping the project root.
Reject case-insensitive destination collisions. Neither endpoint nor SDK follows
symlinks outside its project. Transport decoding must not bypass these checks.

Do not publish source inputs or private metadata as outputs. In particular,
scenario.toml, synchronized source files, .session.json, .project.json,
.sync.sqlite and .git must not be overwritten. A changed effective scenario is
a separately named checkpoint, not an instruction to replace source TOML.

Input sync keeps its existing workspace-relative format. This contract does not
change [input upload paths](upload-manifest.md) or add whole-folder reconciliation.

## Response envelope

Keep the existing status/kind/data envelope. Add `outputs` at its top level,
alongside data, so the SDK handles files before unwrapping the operation report.
Do not put large artifact contents in data or base64-encode them.

Illustrative build response; IDs, hashes and byte count are placeholders:

```json
{
  "status": "OK",
  "kind": "json",
  "data": {"valid": true, "stage": "scenario_build"},
  "outputs": {
    "version": 1,
    "project_id": "<project ID>",
    "operation_id": "<operation ID>",
    "sequence": 1,
    "input_revision": 1,
    "input_hash": "<64 lowercase hexadecimal characters>",
    "files": [{
      "path": "compiled_scenario.json",
      "role": "compiled_scenario",
      "size": 1234,
      "sha256": "<64 lowercase hexadecimal characters>",
      "media_type": "application/json",
      "download_path": "/projects/<project ID>/operations/<operation ID>/files/compiled_scenario.json"
    }],
    "requires": []
  }
}
```

| Field | Required | Meaning |
| --- | --- | --- |
| outputs.version | Yes | Integer 1, the delivery protocol version. |
| outputs.project_id | Yes | Server-issued project ID matching the requesting Project handle. |
| outputs.operation_id | Yes | 32 lowercase hexadecimal characters identifying this execution/retry group. |
| outputs.sequence | Yes | Positive, monotonically increasing publication sequence within this server project. Retries retain it. |
| outputs.input_revision | Yes | Nonnegative synchronized input revision used by the operation. |
| outputs.input_hash | Yes | SHA-256 input identity, or null only before inputs have been synchronized. |
| outputs.files | Yes | Array announcing files created/updated by this operation; empty for a no-op. |
| outputs.requires | No | Array of exact prior output versions required for this operation's durable checkpoint. Omission means empty. Descriptor format is the same as files. |
| outputs.state | No | Small server-generated checkpoint summaries for status discovery; these do not replace validation of the actual files and prerequisites. |

Operations participating in artifact delivery must include outputs, even when
files is empty. Session registration, project creation, input sync and close keep
their separate contracts; changing state alone does not require artifact output.
Read-only calls producing no artifact may omit outputs. Unknown protocol versions must
stop delivery rather than silently ignore required outputs. The SDK does not
mistake status=OK or data.valid=true for proof that local delivery is complete.

## File descriptors and versions

| Descriptor field | Required | Meaning |
| --- | --- | --- |
| path | Yes | Project-relative logical destination, as defined above. |
| role | Yes | Nonempty descriptive role, such as compiled_scenario, result, placements, feature_cache, checkpoint or report. New roles do not require planner code in the SDK. |
| size | Yes | Nonnegative integer: exact number of saved file bytes. |
| sha256 | Yes | SHA-256 of those bytes, 64 lowercase hexadecimal characters. It is the immutable content version; no separate mutable file-version counter is required. |
| download_path | Yes | Service-relative HTTP path for this exact version. It stays under the configured service origin and project authorization scope. It is not an OS path or an external URL. |
| media_type | No | MIME type; defaults to application/octet-stream. It does not tell the SDK how to interpret planning contents. |

The server must finish and atomically publish a file before advertising it.
The operation journal binds each descriptor to immutable bytes. A subsequent
operation may update the same logical filename, but a prior download_path must
still deliver its advertised bytes while that server project exists. Internal
snapshot/content-storage layout is an implementation detail.

Duplicate identical descriptors may be deduplicated; conflicting versions for
one destination in the same response are invalid. requires references only
generated-output dependencies, never client source/private files. It allows a
client missing an earlier local file to complete the current checkpoint without
scanning/synchronizing the server folder. The server must announce all necessary
dependencies rather than assume that a filename proves successful prior delivery.

Cached results can have files=[] and list the reused result/checkpoint under
requires. The SDK skips byte transfers only when the exact local file version
is verified; a missing or changed local file must be downloaded even if a receipt
for an older save exists. Do not use size or modification time alone as identity.

## HTTP download and operation recovery

The v1 routes below are implemented for published operation records.
Compilation also records running/failed execution states; other producers remain
to be integrated.
They use X-Project-Token and do not require a live worker or user-session prefix:

| Method and path | Purpose |
| --- | --- |
| GET /projects/{project_id}/operations/{operation_id}/files/{path} | Stream an authorized file version listed in that operation record. URL-encode path segments; the decoded logical path obeys the rules above. |
| GET /projects/{project_id}/operations/{operation_id} | Recover execution status and the recorded response/output inventory after response loss or a failed local save. |

Download only listed files; these routes are not arbitrary server-filesystem
access. An HTTP 200 download contains the original file bytes. Content-Type
reflects the descriptor when supplied. The SDK checks the decoded file bytes
against size and sha256 before installation, independently of HTTP encoding.
Byte-range resume is optional and is not required by v1; a whole-file retry must
work. No authentication token or server absolute path is embedded in download_path.

The SDK supplies X-Operation-ID on artifact-producing project calls. It creates
a random 128-bit ID (32 lowercase hexadecimal characters), records the pending ID
and request identity locally before dispatch, and reuses it only when retrying
that execution. Failure to save the pending record prevents dispatch. The server
may issue one when an external caller omits
it, but such a caller cannot recover an entirely lost first response by ID.

The server persists the normalized request identity, state, report and published
output inventory. Repeating the same operation ID and request returns completed
output without rerunning planning; a different request with that ID returns
HTTP 409 operation_conflict. A still-running retry returns HTTP 409
operation_in_progress. The recovery GET returns data.state as running, completed
or failed; for a finished operation it also returns data.report and the outputs
inventory at the normal envelope level. Recovery/download never starts planning.

Missing/unauthorized projects retain the project's existing authentication
errors. Unknown operation IDs return 404 operation_not_found. A previously
advertised file version that is unavailable returns 410 output_version_unavailable;
it must not silently serve a newer file or cause automatic replanning.

Technical failure before publication can leave a failed execution record without
an outputs inventory. Recovery returns its sanitized valid=false report, not a
successful delivery/checkpoint. Reusing this failed ID returns HTTP 409
operation_failed; fixing the cause and starting a new operation is explicit.
A process interruption can leave a running reservation. It is not automatically
rerun, and recovery prefers an already committed publication over its reservation.

## SDK completion and failures

One project-bound handler serves lifecycle and planner calls. It must:

1. Read outputs before discarding the response envelope; use the issuing Project
   handle, not PlanningClient.project, to choose the destination and credential.
2. Validate identities/paths and process the announced files plus required versions.
3. Stream missing/changed files to local staging without loading them into JSON.
4. Verify byte counts and hashes, then install files atomically and commit a local
   delivery record containing operation ID, sequence, input identity and versions.
5. Return the original report only after all required delivery succeeds.

Per-file atomic replacement is necessary but does not alone establish a complete
multi-file checkpoint. Commit its completion record last; failed/interrupted
delivery remains pending and recoverable. Locally edited source files are not
replaced. Artifacts belong to their declared input revision, not automatically
to newer unsynchronized source edits.

Serialize state-changing calls and output installation for a local project. An
older publication must not overwrite a newer local checkpoint; sequence orders
these publications. Recovering an older operation must not silently roll back
current files. Exact historical versions may be retained separately as needed.

Planning failure and transfer failure are distinct. Expected planning failures
may return safe partial artifacts with data.valid=false; process those outputs
before returning the failure report. Never advertise partially written files or
an inconsistent checkpoint as complete. After transfer/save/hash failure, return
no successful SDK result, retain operation identity/original diagnostics for
retry, leave the server project recoverable and keep prior valid local output
where possible. Do not retry the planning algorithm to repair a failed download.

## Features checkpoints and close

Feature-producing operations/batches save cache updates on the server and list
them as output files. Large caches should use cursor/delta or versioned chunk
artifacts, not force a full-cache download on every call. Advance local cursors
only with successful checkpoint delivery. Feature-cache validation/merging stays
server-owned; generic SDK delivery does not evaluate features or planner data.
Delta/chunk files use distinct logical paths; delta bytes must not replace a
complete features.json as though they were the full cache. Their implemented
file/index format is defined in [feature checkpoints](feature-checkpoint.md).

Checkpoint contents, resume boundaries and validation rules are defined by the
[ongoing planning contract](planning-checkpoint.md). A final result or a
placement file is not automatically a checkpoint for an ongoing project.
Transporting a file does not itself implement restoration into a new server ID.

Explicit close performs no output collection or downloads. It verifies local
receipts and bytes, releases resources and deletes server storage; pending or
incomplete delivery blocks deletion. Timeout or
disconnection preserves server storage. Fresh-project restoration is implemented
by the [restoration contract](project-restoration.md). Server acknowledgement
and deletion gates are implemented by the [close contract](project-close.md). No general folder sync or extra user save call
is required.

## Initial restoration from a converted demonstration

SDK v2 accepts `project.restore(archive=path)` after input synchronization into
an empty remote project. This uploads a raw standard restore ZIP; the SDK does
not parse a legacy result, compile a scenario or decide checkpoint readiness.
All validation and identity rebinding remain in the existing server restore
operation. Returned artifacts are delivered and receipted normally.

Use either `archive` or `source_project_id`, never both. Without `archive`, the
existing local receipt-based restoration remains unchanged. Input identity must
match, including workspace-relative paths; inspect `report['restored']` rather
than assuming every checkpoint was adopted merely because the call succeeded.

Converted solutions retain original result/cache hashes and explicit migration
provenance. Restoring one does not certify that planning was rerun against the
current quality target. Its saved metrics and topology remain authoritative
until the user explicitly requests further planning or metric computation.
