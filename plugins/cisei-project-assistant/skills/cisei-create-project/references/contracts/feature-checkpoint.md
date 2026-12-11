# Incremental raw-feature checkpoints v1

Implemented for SDK v2 Graph/Cell/Mesh metric computation and Mesh repeater addition.
These are generated outputs, not entries in scenario.toml's input `[files]`.
The original SDK's single-file [features.json](features.json.md) remains unchanged.

Full and selective extraction, automatic group isolation and optional named
cache versions use this same index/chunk format. See the
[feature extraction contract](feature-extraction.md). Group selection changes
which records are calculated; it does not introduce a new file format or a
directory per cache name.

## Files

| Path | Purpose |
| --- | --- |
| `outputs/features/index.json` | Describes the current complete raw cache. |
| `outputs/features/<generation>/<start>-<stop>.json` | Contains only the records added in that interval. |

Paths are project-relative. Generation is a random 32-character lowercase
hexadecimal ID. Intervals use zero-based positions; start is inclusive and stop
is exclusive. Records are ordered by cache insertion. Existing records are
immutable within a generation; replacing the cache creates a new generation.

The index is JSON with these required fields:

| Field | Value or meaning |
| --- | --- |
| format | `cisei-feature-cache-index` |
| version | Integer 1. |
| generation | Cache generation ID. |
| entry_count | Nonnegative total number of records. |
| cursor | `<generation>:<entry_count>` |
| chunks | Ordered array of objects containing path, start and stop. Intervals cover every position exactly once, with no gaps or overlap. Empty for an empty cache. |

Each chunk is JSON with format `cisei-feature-cache`, version 1 and an entries
array using the existing [raw-record contract](features.json.md). Additional
required fields generation, start and stop identify its interval. The number of
entries must equal stop minus start. Duplicate request keys across chunks are
invalid. Generation and intervals must agree with the index.

The writer currently limits each new chunk to 256 records. It serializes appended
records directly from the server cache, without first copying or encoding the
entire accumulated cache. Restoration reads and validates one chunk at a time;
the restored raw cache itself still lives in server memory.

## Operation and delivery

These calls participate in [operation output delivery](operation-outputs.md):

- `project.graph.compute_metrics(...)`
- `project.cell.compute_metrics(...)`
- `project.mesh.compute_metrics(...)`
- `project.mesh.add_repeaters(...)`

Their HTTP endpoints accept X-Operation-ID. The journal binds the ID to the
normalized endpoint and request parameters. Repeating the same ID replays the
saved response; changed parameters give operation_conflict. Recovering files does
not recompute metrics, repeat infrastructure search or call the features service.

The response's outputs.files lists new chunks (role feature_cache) and the
updated index (role feature_cache_index). outputs.requires lists the exact prior
chunk versions needed for the complete cache. On no change, files is empty and
requires includes the current index and all chunks. The normal transport supplies
each file's size, SHA-256 and authenticated download reference. No full-cache
JSON is embedded in the operation report.

SDK v2 verifies local versions, downloads missing/changed files and commits its
local completion receipt last. Users make no extra save/sync call. The SDK does
not merge records, validate feature semantics or advance a separate cache cursor.
The index cursor is usable as a completed checkpoint only with successful
delivery of the entire required file set. A partially saved index/file set is
not a complete checkpoint.

## Failures and recovery

An operation that fails after fetching some valid records can return valid=false
with safe raw-cache outputs. SDK delivery happens before that failure report is
returned. This preserves reusable work; it does not turn failed planning into
success or claim that partial metric state is recoverable.

If persistence fails, the API does not report success. The previous published
cache checkpoint remains the recovery point. Publication and its current-cache
journal pointer commit in the same transaction. Unpublished mutable files or
staging remnants are not restoration sources.

If transfer/local saving fails, the SDK raises OutputDeliveryError and leaves
delivery pending. `project.recover_operation(id)` retries the saved output set.
It does not fetch features or rerun the original operation. Older checkpoint
recovery cannot overwrite a newer local publication.

When activating a saved server project, the server restores the last published
feature checkpoint. It verifies immutable file sizes/hashes, index/chunk identity,
record syntax, continuity and duplicate keys before exposing the cache. Invalid
or missing members block activation with invalid_feature_checkpoint; they are
not silently discarded. Raw records remain reusable across input changes when
their full extraction request keys match.

Explicit close performs no feature exports or downloads. It verifies saved
local files and receipts before deleting server storage; see
[explicit close](project-close.md). Timeout/reset preserves storage.
Uploading saved generated artifacts into a new server project is implemented by
[restoration](project-restoration.md), separately from input sync.
Candidates, metric completion, tuning edits and Mesh execution
checkpoints are implemented by [step 5's planning contract](planning-checkpoint.md).
Terrain point samples/base heights are not part of this
raw link-feature cache.
