# Restore saved projects v1

Implemented for SDK v2 generated artifacts with completed local delivery records.
Restoration creates usable server-side files; activation subsequently loads their
state into a worker. It does not compile, tune, search for repeaters or solve.

## SDK sequence

When the old server copy no longer exists, explicitly create a new identity:

```python
project = client.open_project(folder, mode="new")
project.sync()                   # Source inputs, using the existing input protocol.
report = project.restore()      # Saved generated files, using this protocol.
status = project.status()       # Disk state; this does not create a worker.

if report["valid"] and report["restored"]["compiled"]:
    activation = project.activate()
    status = project.status()   # Now includes this session's in-memory prerequisites.
```

Opening still transfers nothing. A failed resume never silently creates another
project. If the old server project exists, ordinary resume/activate already uses
its stored state; restoration into it is rejected. Explicit close deletes server files after local receipt verification; see the
[close contract](project-close.md). Timeout/disconnection retains storage.

restore(source_project_id=None) selects the most recent prior project identity
with completed deliveries recorded in this local folder. The argument permits
an explicit source identity. Selection uses delivery metadata, not planner or
feature interpretation in the SDK. Local files must still provide the declared
versions needed for the chosen checkpoint.

## Inputs and outputs

Inputs and generated outputs both participate in reopening, using separate APIs:

| Transfer | Contents |
| --- | --- |
| sync | scenario.toml and selected source files, preserving workspace-relative paths. |
| restore | Compiled scenario, current raw-cache index/chunks, planning checkpoint, generated placements, Mesh preparation and saved results. |

The SDK transfers current checkpoint dependencies and known saved output files.
A saved result can remain available for inspection while the current planning
checkpoint has only partial metrics; its presence does not mark the active
planning stage as solved. Obsolete cache generations are not made current.
Private session credentials, local delivery databases, Git files, temporary files
and unrelated directory contents are not uploaded.

The server requires a new destination containing synchronized inputs but no
registered generated state. It never overwrites source files or replaces an
already active/saved planning project through restoration.

## HTTP and archive

`POST /projects/{project_id}/restore` uses X-Project-Token, Content-Type
application/zip and the standard X-Operation-ID. External callers may omit the
operation ID; the response then supplies one. Repeating an ID with the same
canonical manifest replays the recorded response. Different manifests conflict.

The upload is a streamed ZIP_STORED archive with uncompressed regular members:

| Member | Meaning |
| --- | --- |
| .restore-manifest.json | The versioned inventory described below. |
| objects/&lt;sha256&gt; | Raw bytes of one local file version, deduplicated by content hash. |

The manifest's required fields are:

| Field | Meaning |
| --- | --- |
| version | Integer 1. |
| source_project_id | Prior project UUID; a provenance identifier, not a credential. |
| checkpoints | Optional compiled/features/planning entries holding the respective completed operation output inventories. The table itself is required. |
| extras | Array of known standalone placement, result or Mesh preparation descriptors, with input_hash and input_revision. |
| objects | Array of sha256/size records matching every object member exactly. |

Output inventories use [the existing descriptor contract](operation-outputs.md).
Their old download references are provenance only: the new server does not call
the old service or access its filesystem. Logical paths remain project-relative.
Archive members are content hashes, so multiple declared versions of a logical
filename cannot overwrite each other during extraction. Duplicate members,
unlisted objects, aliases, private paths, role/path mismatches and bad hashes
are rejected. Metadata hashes identify versions; they are not signatures.

## Validation and rebinding

The server stages the upload separately from its live project files and checks
the synchronized input syntax. Saved compilation is eligible when its recorded
input hash matches the destination's synchronized input hash. A different
workspace-relative input layout can change that hash even if file contents look
similar; rebuilding is then required.

For matching inputs, the server validates recorded provenance, compiled
instances/references, feature records, checkpoint prerequisites, placement syntax,
Mesh inventory membership and saved result consistency. It reuses the existing
loaders and validation rules. A stage label alone cannot make an operation ready.

Only known provenance fields are rebound: project IDs/revisions, compiled-file
identity and dependent result parameter/solution hashes. Node/device/interface
IDs, geometry, selected topology, metric costs, tuning values and feature-cache
generation are preserved. Rebinding can change result parameter hashes without
running the algorithm; use the restored current result/status rather than an old
parameter hash when making subsequent requests.

All accepted files and their checkpoint pointers are published together. The
response uses normal automatic [output delivery](operation-outputs.md), including
rewritten compiled/checkpoint/result files. SDK completion requires their verified
local save. An existing local output from the prior identity is replaceable only
if its bytes still match a known delivery record and it is not a source input.

## Feedback and failure

The report contains valid/issues, restored flags for compiled/features/planning,
result/placements/mesh_preparation,
source_project_id, the restored boundary, next_action and status_path.

- Changed inputs produce saved_inputs_changed warnings. Independent raw features
  can still be restored; stale compiled/planning state is not activated. The next
  action is build when no matching compilation was restored.
- A different saved compiled version invalidates the older planning checkpoint
  or result, with a warning identifying what was skipped.
- Missing/damaged required artifacts or inconsistent current checkpoints make
  restoration invalid. No partial generated state is installed.
- Installation errors roll back new files. Interrupted installations are
  reconciled under the project lock before later operations; committed published
  state wins over an unfinished installation marker. Later inputs or published
  outputs are not deleted by rollback of an older installation.
- Lost responses/download failures are recovered with project.recover_operation(id),
  without reimporting or recomputing. A new attempt against already restored
  storage is rejected and can announce its current required output versions.

Malformed transport archives use HTTP 422. Expected artifact validation errors
return valid=false with structured issues. Authentication, operation conflicts
and storage failures retain their normal HTTP error classes.

Saved artifacts are user files and remain subject to server validation. This
protocol restores current SDK v2 formats, not arbitrary legacy bundles or
instruction-level state from a running process.

## Cache-only transfer between local projects

SDK v2 `destination.restore_features_from(source_project)` uses the same archive
and server endpoint, selecting only the source's most recent completed feature
checkpoint and verified raw-cache objects. It excludes compiled/planning/result
state and credentials. Receipts and files are read from the source Project's
local folder; server-side source storage is not required. The destination must
have synchronized inputs and no generated state, as for ordinary restoration.
The server validates and publishes the cache under the destination identity.
No feature extraction, solving or input rewriting occurs. After transfer, build
and activate normally. This enables LTE-to-hybrid raw-feature reuse without
turning the LTE solution into an installed topology or importing fixed ranks.
