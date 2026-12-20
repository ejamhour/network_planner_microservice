# Explicit project close

`project.close()` verifies the files already saved on the client, releases
planning/features resources, and deletes the server project directory. It does
not download files or synchronize a folder. Timeout, worker reset and
disconnection preserve project storage.

## Sequence and API

1. `GET /projects/{project_id}/close-requirements`, authenticated with
   `X-Project-Token`, returns the synchronized input identity, publication
   sequence, input files relative to the workspace, generated files relative to
   the project, and `inventory_sha256`. File entries contain `path`, `size` and
   `sha256`; generated entries also identify their producing `operation_id`.
   The top-level `operation_id` identifies the latest publication. No server
   filesystem path is exposed.
2. The SDK checks that no local operation is pending, that the latest completed
   output receipt exists, and that every listed local file matches its size and
   hash. Inputs promoted from generated files have input ownership. Historical
   versions overwritten at the same logical path are not required; the latest
   saved version of every generated path is checked, including feature chunks.
3. `POST /{user_id}/projects/{project_id}/close`, authenticated with both
   `X-Token` and `X-Project-Token`, sends
   `{"inventory_sha256": "<verified inventory hash>"}`. This is an acknowledgement
   from the client, not independent proof that a remote filesystem is durable.
4. Under the worker lock and the input/publication transactions, the server
   rejects unfinished operations or a changed inventory. After successful
   features cleanup, it records authenticated deletion intent, removes the
   project directory, and returns `closed=true, deleted=true`.
5. The SDK atomically marks `.session.json` with `state="closed"`. The output
   receipts and all project files remain local. No successful return occurs
   before this metadata update completes.

`inventory_sha256` binds the input identity, sequence and exact file inventory;
it does not act as an authentication token. Another active project must be
closed explicitly. The SDK never prompts or automatically closes it.

## Errors and retry

- Missing/changed local outputs or an incomplete receipt raise
  `OutputDeliveryError`; recover an operation containing the current versions
  and retry close. Explicit `save_result()` can retrieve a still-current result
  from an earlier operation. Recovery never rolls back a newer checkpoint.
- Changed local inputs block close. Synchronize those edits explicitly first.
- `409 project_busy` means an operation is running or has an unresolved running
  reservation. Recover its status; close does not cancel planning.
- `409 close_inventory_changed` means server state changed after verification.
  Repeat the verification/close sequence.
- `503 project_cleanup_failed` means resource or filesystem cleanup failed.
  Retry close. Before deletion intent, the project remains open. After deletion
  intent, ordinary project access is fenced, even if removal was partial.
- A lost successful reply can be retried with the same project credential.
  A small private `temp/.closed/{project_id}.json` receipt retains only identity,
  credential hash and deletion metadata. It contains no inputs, compiled
  scenario, features or results. It supports authenticated cleanup retries
  without recreating the project folder. Collection of these receipts is future
  garbage-collection work.

If the local session update fails after server deletion, retry close using the
existing recovery metadata. A retry for an already deleted project does not
release or replace a different active project.

## Reopening

Resume is for an interrupted project still present on the server. A session
marked closed cannot be resumed. Opening the folder again automatically creates a new identity.

```python
project = client.open_project(folder)
project.sync()
report = project.restore()
if report["valid"] and report["restored"]["compiled"]:
    project.activate()
```

The [restoration contract](project-restoration.md) defines the supported saved
boundaries and stale-input rules. Arbitrary legacy artifacts without SDK v2
completed receipts are not silently treated as resumable projects.

Advanced Mesh close completeness includes the last committed paused/accepted
network, retry configuration/position and the current proposal decision record
plus its associated proposal artifact. Reopening restores a pending decision
without searching again. Interrupted jobs are reconciled before checking close
requirements; an active job must finish before close can delete its storage.
