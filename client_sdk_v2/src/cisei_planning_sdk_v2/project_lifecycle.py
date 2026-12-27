"""Local file operations for the remote project lifecycle.

Sync selects declared inputs and uploads raw bytes. Restore sends previously
saved generated artifacts and receipts for server-side validation. Close checks
already-saved files before acknowledging deletion; it never downloads outputs.
Scenario parsing, compilation and planning remain server responsibilities.
"""
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import TemporaryFile
from uuid import uuid4
import warnings
from zipfile import ZIP_STORED, ZipFile

import tomlkit

from .output_delivery import _destination, _digest, OutputDeliveryError
from .errors import SavedArtifactsUnavailable

CHUNK_SIZE = 1024 * 1024
SYNC_MANIFEST_NAME = ".sync-manifest.json"
RESTORE_MANIFEST_NAME = ".restore-manifest.json"
RESTORE_GROUPS = {"compiled": "compiled_scenario", "features": "feature_cache_index", "planning": "planning_checkpoint"}


# Input synchronization

def sync_project(project, *, files=None):
    client = project._client
    if client.base_url != project.server_url:
        raise ValueError("Remote project belongs to another server; credential was not sent")
    if project.path.relative_to(client.workspace).as_posix() != project.project_path:
        raise ValueError("Project moved within the workspace; restore its relative path or create a new remote project before sync")
    if project.resumed and files is None:
        state = project.status(include_runtime=False)
        if state.get("pending_proposal", {}).get("state") == "awaiting_decision":
            project.mesh.get_proposal()
            warnings.warn("Pending Mesh proposal recovered. Decide before synchronizing local edits.", stacklevel=2)
            project.sync_report = {"skipped": True, "reason": "pending_proposal"}
            return project.sync_report
    scenario = _checked_source(project.scenario_path, client.workspace)
    scenario_bytes = None
    if files is None:
        scenario_bytes = scenario.read_bytes()
        document = tomlkit.parse(scenario_bytes.decode("utf-8")).unwrap()
        paths = list(_file_paths(document.get("files", {})))
    else:
        if isinstance(files, (str, Path)):
            raise TypeError("files must be a sequence of project-relative paths")
        paths = [str(path) for path in files]
    selected = {scenario.relative_to(client.workspace).as_posix(): scenario}
    for name in paths:
        if not isinstance(name, str) or not name.strip() or "\\" in name or PureWindowsPath(name).anchor or Path(name).is_absolute():
            raise ValueError("Input references must be relative paths using '/' separators")
        source = Path(os.path.abspath(scenario.parent / name))
        source = _checked_source(source, client.workspace)
        selected[source.relative_to(client.workspace).as_posix()] = source
    from .placement_layers import layer_files, migrate_legacy
    legacy = project.path / "outputs/applied_antenna_placements.toml"
    if legacy in selected.values():
        raise ValueError("A declared input cannot also be a legacy placement override")
    backup = None
    if legacy.exists():
        with project._outputs._call_lock():
            backup = migrate_legacy(project.path)
    if backup:
        warnings.warn(f"Migrated legacy placements to layer 001. Original saved in {backup}", stacklevel=2)
    layers = {p.relative_to(client.workspace).as_posix(): p for p in layer_files(project.path)}
    if selected.keys() & layers.keys():
        raise ValueError("Working layers cannot be permanent inputs")
    manifest = {"placement_layers": [], "version": 1, "project_path": project.project_path,
                "scenario_file": scenario.relative_to(client.workspace).as_posix(), "files": []}
    with TemporaryFile(mode="w+b") as payload:
        with ZipFile(payload, mode="w", compression=ZIP_STORED, allowZip64=True) as archive:
            for relative, source in sorted((selected | layers).items()):
                digest = sha256()
                size = 0
                with archive.open(relative, "w", force_zip64=True) as destination:
                    if source == scenario and scenario_bytes is not None:
                        destination.write(scenario_bytes)
                        digest.update(scenario_bytes)
                        size = len(scenario_bytes)
                    else:
                        with source.open("rb") as stream:
                            while chunk := stream.read(CHUNK_SIZE):
                                destination.write(chunk)
                                digest.update(chunk)
                                size += len(chunk)
                manifest["placement_layers" if relative in layers else "files"].append({"path": relative, "size": size, "sha256": digest.hexdigest()})
            archive.writestr(SYNC_MANIFEST_NAME, json.dumps(manifest))
        # Record ownership before dispatch; even a lost sync response must not
        # allow generated outputs to overwrite the uploaded source files.
        project._outputs.remember_inputs(
            str(Path(row["path"]).relative_to(project.project_path)).replace("\\", "/")
            for row in manifest["files"]
            if Path(row["path"]).is_relative_to(project.project_path))
        payload.seek(0)
        report = client._request(
            "post", f"/projects/{project.project_id}/sync",
            headers={"X-Project-Token": project._recovery_token, "Content-Type": "application/zip"},
            data=payload, allow_redirects=False,
        )["data"]
    # A removed number can be allocated again after a successful explicit sync.
    with project._outputs._journal() as journal:
        for (name,) in journal.execute(
                "SELECT path FROM files WHERE project=? AND path GLOB 'outputs/antenna_placements_[0-9]*.toml'",
                (project.project_id,)).fetchall():
            if f"{project.project_path}/{name}" not in layers:
                journal.execute("DELETE FROM files WHERE project=? AND path=?", (project.project_id, name))
    project.sync_report = report
    return report


def _checked_source(source, workspace):
    if (not source.is_relative_to(workspace) or not source.resolve().is_relative_to(workspace)
            or source.is_symlink() or source.resolve() != source):
        raise ValueError("Input file must remain inside the workspace without symlink aliases")
    if any(part.casefold() in {".session.json", ".git", ".outputs"} for part in source.relative_to(workspace).parts):
        raise ValueError("Session credentials and Git metadata are not project inputs")
    if not source.is_file():
        raise FileNotFoundError(f"Missing sync input: {source.name}")
    return source


def _file_paths(value):
    """Walk file-list containers only; the server interprets their role names."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _file_paths(child)
    elif isinstance(value, list):
        for child in value:
            yield from _file_paths(child)
    else:
        raise ValueError("[files] entries must be paths, arrays or tables of paths")


# Saved-artifact restoration

def backup_generated_outputs(folder):
    """Keep old local outputs separate from a fresh build."""
    sources = [_destination(folder, name) for name in ("compiled_scenario.json", "result.json", "outputs")]
    sources = [source for source in sources if source.exists()]
    if not sources:
        return
    backup = folder / ".outputs" / "rebuild-backups" / uuid4().hex
    if backup.resolve() != backup.absolute() or not backup.resolve().is_relative_to(folder.resolve()):
        raise ValueError("Invalid generated-output backup path")
    backup.mkdir(parents=True)
    for source in sources:
        if source.name == "outputs":
            from .placement_layers import layer_files
            keep = set(layer_files(folder))
            (backup / source.name).mkdir()
            for child in source.iterdir():
                if child not in keep:
                    child.rename(backup / source.name / child.name)
        else:
            source.rename(backup / source.name)
    print(f"Previous generated outputs preserved in {backup}", flush=True)


def restore_after_sync(project, *, require_planning, features_from):
    """Prefer live state, then local checkpoints, then an optional cache seed."""
    from .project import _checked
    state = project.status(include_runtime=False)
    if not state["operations"]["restore"]["ready"]:
        if require_planning and state.get("saved_boundary") not in (
                "solution", "mesh_pruned", "metrics", "candidates", "mesh_preparation"):
            raise SavedArtifactsUnavailable("No planning checkpoint is ready to resume")
        return {"skipped": True, "reason": "restore_not_required"}
    folder = project.path
    saved = any((folder / name).is_file() for name in (
        "outputs/planning/checkpoint.json", "restore-inventory.json",
        "compiled_scenario.json", "outputs/features/index.json"))
    if require_planning:
        archive = folder / "migration.zip"
        if not saved and not archive.is_file():
            raise SavedArtifactsUnavailable("A saved planning checkpoint is required")
        if (folder / "outputs/planning/checkpoint.json").is_file() or not archive.is_file():
            archive = None
        report = _checked(project.restore(archive=archive), True)
        if not report.get("restored", {}).get("planning"):
            raise SavedArtifactsUnavailable("A saved planning checkpoint is required")
        return report
    if not saved:
        if features_from is None:
            return {"skipped": True, "reason": "no_saved_artifacts"}
        return _checked(project.restore_features_from(features_from), True)
    try:
        report = project.restore()
    except (SavedArtifactsUnavailable, FileNotFoundError) as exc:
        warnings.warn(str(exc), stacklevel=2)
        return {"skipped": True, "reason": "incomplete_saved_artifacts"}
    recoverable = {"no_saved_artifacts", "saved_artifact_missing", "incomplete_saved_checkpoint",
                   "invalid_saved_checkpoint", "invalid_saved_artifact", "invalid_saved_compilation"}
    if report.get("valid") is False and report.get("issues") and all(
            i.get("code") in recoverable for i in report["issues"]):
        warnings.warn("Incomplete saved outputs. A fresh build is required.", stacklevel=2)
        return report
    return _checked(report, True)

def restore_project(project, *, source_project_id=None, archive=None):
    """Upload saved generated artifacts after sync; do not compile or activate."""
    if archive is not None:
        if source_project_id is not None:
            raise ValueError('Choose archive or source_project_id, not both')
        # Opaque file transfer: all manifest and scenario checks remain server-side.
        with Path(archive).open('rb') as payload:
            digest = sha256()
            while chunk := payload.read(CHUNK_SIZE):
                digest.update(chunk)
            payload.seek(0)
            return project._outputs.request('post', 'restore', artifact_operation=True,
                request_identity={'archive_sha256': digest.hexdigest()},
                headers={'Content-Type': 'application/zip'}, data=payload)
    requested_source_id = source_project_id
    with project._outputs._journal() as journal:
        if source_project_id is None:
            rows = journal.execute("SELECT project, MAX(rowid) FROM operations WHERE project != ? AND complete=1 AND json_extract(response, '$.outputs') IS NOT NULL GROUP BY project ORDER BY MAX(rowid) DESC", (project.project_id,)).fetchall()
            source_project_id = rows[0][0] if rows else project.project_id
        inventories = [json.loads(row[0]) for row in journal.execute(
            "SELECT json_extract(response, '$.outputs') FROM operations WHERE project=? AND complete=1 AND json_extract(response, '$.outputs') IS NOT NULL ORDER BY json_extract(response, '$.outputs.sequence') DESC", (source_project_id,))]
    if not any(item['role'] in RESTORE_GROUPS.values() for inventory in inventories
               for item in inventory['files'] + inventory.get('requires', [])):
        portable = _portable_restore_inventory(project, requested_source_id)
        if portable is not None:
            inventories = [portable]
            source_project_id = portable['project_id']
    groups, extras, names = {}, {}, set()
    proposal_inventory = None
    for inventory in inventories:
        descriptors = inventory["files"] + inventory.get("requires", [])
        if proposal_inventory is None and any(item["role"] == "mesh_proposal_state" for item in inventory["files"]):
            proposal_inventory = inventory
        for group, role in RESTORE_GROUPS.items():
            if group not in groups and any(item["role"] == role for item in descriptors):
                groups[group] = inventory
        for item in inventory["files"]:
            if item["role"] in {"placements", "result", "mesh_preparation", "mesh_proposal_state"} and item["path"] not in extras:
                extras[item["path"]] = {"file": item, "input_hash": inventory["input_hash"], "input_revision": inventory["input_revision"]}
    if proposal_inventory is not None:
        for item in proposal_inventory["files"] + proposal_inventory.get("requires", []):
            if item["role"] == "mesh_proposal":
                extras[item["path"]] = {"file": item, "input_hash": proposal_inventory["input_hash"], "input_revision": proposal_inventory["input_revision"]}
    for group, inventory in groups.items():
        for item in inventory["files"] + inventory.get("requires", []):
            if (group == "compiled" and item["role"] in {"compiled_scenario", "placement_layer"}
                    or group == "features" and item["role"] in {"feature_cache", "feature_cache_index"}
                    or group == "planning" and item["role"] not in {"compiled_scenario", "feature_cache", "feature_cache_index", "placement_layer"}):
                names.add(item["path"])
    names.update(extras)
    objects = {}
    for name in sorted(names):
        source = _destination(project.path, name)
        if source.is_file():
            size, digest = _digest(source)
            objects.setdefault(digest, (source, size))
    manifest = {"version": 1, "source_project_id": source_project_id,
        "checkpoints": groups, "extras": list(extras.values()),
        "objects": [{"sha256": digest, "size": size} for digest, (_, size) in sorted(objects.items())]}
    encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    with TemporaryFile(mode="w+b") as payload:
        with ZipFile(payload, "w", compression=ZIP_STORED, allowZip64=True) as archive:
            archive.writestr(RESTORE_MANIFEST_NAME, encoded)
            for digest, (source, size) in objects.items():
                actual, count = sha256(), 0
                with source.open("rb") as reader, archive.open("objects/" + digest, "w", force_zip64=True) as writer:
                    while chunk := reader.read(1024 * 1024):
                        writer.write(chunk)
                        actual.update(chunk)
                        count += len(chunk)
                if actual.hexdigest() != digest or count != size:
                    raise OSError("A saved artifact changed during restoration upload; retry from a stable local checkpoint")
        payload.seek(0)
        return project._outputs.request("post", "restore", artifact_operation=True,
            request_identity={"manifest_sha256": sha256(encoded).hexdigest()},
            headers={"Content-Type": "application/zip"}, data=payload)


def _portable_restore_inventory(project, source_project_id=None):
    """Verify a distributed snapshot without shipping private delivery databases.

    Only file identities are imported locally. The server still validates and
    rebinds the compilation, feature cache and planning checkpoint on restore.
    """
    path = _destination(project.path, 'restore-inventory.json')
    if not path.is_file():
        return None
    document = json.loads(path.read_text(encoding='utf-8'))
    if document.get('version') != 1:
        raise ValueError('Unsupported portable restore inventory version')
    inventory = document['inventory']
    if source_project_id is not None and inventory['project_id'] != source_project_id:
        raise ValueError('Portable restore inventory belongs to another source project')
    # A legacy export was a derived view. It is not an input or a prerequisite
    # for recovering a portable snapshot (including on CRLF checkouts).
    for group in ("files", "requires"):
        if group in inventory:
            inventory[group] = [item for item in inventory[group]
                                if not (item["role"] == "placements" and
                                        item["path"] == "outputs/antenna_placements.toml")]
    verified = []
    seen = set()
    for item in inventory['files'] + inventory.get('requires', []):
        name = item['path']
        if name.casefold() in seen:
            raise ValueError('Duplicate portable artifact path')
        seen.add(name.casefold())
        # Editable layers are already synchronized. Their current inventory is
        # checked against the saved compilation by the server.
        if item["role"] in {"placement_layer", "applied_placements"}:
            continue
        source = _destination(project.path, name)
        if not source.is_file() or _digest(source) != (item['size'], item['sha256']):
            raise SavedArtifactsUnavailable(f'Portable saved artifact is missing or changed: {name}')
        verified.append(item)
    # Authorize rebinding only exact snapshot bytes, never edited files or inputs.
    with project._outputs._journal() as journal:
        for item in verified:
            if journal.execute('SELECT 1 FROM sources WHERE path=?', (item['path'],)).fetchone():
                raise ValueError('Portable output inventory includes a source input')
        for item in verified:
            journal.execute('INSERT OR IGNORE INTO files VALUES(?,?,?,?,?)',
                (inventory['project_id'], item['path'], item['size'], item['sha256'], inventory['sequence']))
    return inventory


# Explicit close

def close_project(project):
    outputs = project._outputs
    with outputs._call_lock():
        inventory = outputs.request("get", "close-requirements")
        if not inventory.get("closing"):
            with outputs._journal() as journal:
                pending = journal.execute("SELECT id FROM operations WHERE project=? AND complete=0 LIMIT 1", (project.project_id,)).fetchone()
                saved = journal.execute("SELECT 1 FROM operations WHERE project=? AND complete=1 AND json_extract(response, '$.outputs.sequence')=?", (project.project_id, inventory["sequence"])).fetchone()
                versions = set()
                for member in ("files", "requires"):
                    versions.update(journal.execute(
                        "SELECT json_extract(f.value, '$.path'), json_extract(f.value, '$.size'), json_extract(f.value, '$.sha256') "
                        "FROM operations o, json_each(o.response, ?) f WHERE o.project=? AND o.complete=1",
                        (f"$.outputs.{member}", project.project_id)))
            if pending:
                raise OutputDeliveryError(pending[0], None, "Recover the pending operation before closing this project")
            if inventory["sequence"] and not saved:
                raise OutputDeliveryError(inventory["operation_id"], inventory, "The latest output receipt is missing; recover its operation before closing")
            for item in inventory["inputs"]:
                path = PurePosixPath(item["path"])
                if path.is_absolute() or ".." in path.parts or "\\" in item["path"]:
                    raise ValueError("Invalid close input path")
                source = _checked_source(project._client.workspace / path, project._client.workspace)
                if _digest(source) != (item["size"], item["sha256"]):
                    raise ValueError(f"Local input differs from the server: {item['path']}. Synchronize it before closing.")
            for item in inventory["files"]:
                target = _destination(project.path, item["path"])
                if ((item["path"], item["size"], item["sha256"]) not in versions
                        or not target.is_file() or _digest(target) != (item["size"], item["sha256"])):
                    raise OutputDeliveryError(item["operation_id"], inventory,
                        f"Local artifact or its receipt is missing or changed: {item['path']}. Recover its producing operation before closing.")
        report = outputs.request("post", "close", worker=True,
            json={"inventory_sha256": inventory.get("inventory_sha256")})
        if not report.get("closed") or not report.get("deleted"):
            raise ValueError("Server did not confirm project deletion")
        from .project import _save_session
        session = project.path / ".session.json"
        if session.is_symlink():
            raise ValueError("Invalid session metadata path")
        metadata = json.loads(session.read_text(encoding="utf-8"))
        if metadata["project_id"] == project.project_id:
            metadata["state"] = "closed"
            _save_session(session, metadata)
        if project._client.project is project:
            project._client.project = None
        from .context import _clear_current_project
        _clear_current_project(project)
        return report


def restore_features_from(project, source):
    """Package only source cache receipts and bytes; source may be a saved folder."""
    import sqlite3
    source_path = Path(getattr(source, 'path', source)).expanduser().absolute()
    if source_path.resolve() != source_path:
        raise ValueError('Source project must not follow symlinks.')
    if source_path.resolve() == project.path.resolve():
        raise ValueError('Choose a different source project for feature transfer.')
    database = source_path / '.outputs/delivery.sqlite'
    if database.resolve() != database.absolute() or not database.is_file():
        raise FileNotFoundError('Source has no saved output-delivery records.')
    source_id = getattr(source, 'project_id', None)
    if source_id is None:
        session = source_path / '.session.json'
        if session.is_file():
            if session.is_symlink(): raise ValueError('Invalid source project metadata.')
            source_id = json.loads(session.read_text(encoding='utf-8'))['project_id']
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as journal:
        if source_id is None:
            rows = journal.execute('SELECT response FROM operations WHERE complete=1 ORDER BY rowid DESC').fetchall()
        else:
            rows = journal.execute('SELECT response FROM operations WHERE project=? AND complete=1 ORDER BY rowid DESC', (source_id,)).fetchall()
    inventory = None
    for row in rows:
        candidate = json.loads(row[0]).get('outputs', {})
        descriptors = candidate.get('files', []) + candidate.get('requires', [])
        if any(item['role'] == 'feature_cache_index' for item in descriptors):
            inventory = candidate
            break
    if inventory is None:
        raise FileNotFoundError('Source has no completed local feature-cache delivery.')
    roles = {'feature_cache', 'feature_cache_index'}
    source_id = inventory['project_id']
    inventory = {**inventory,
        'files': [item for item in inventory['files'] if item['role'] in roles],
        'requires': [item for item in inventory.get('requires', []) if item['role'] in roles]}
    objects = {}
    for item in inventory['files'] + inventory['requires']:
        path = _destination(source_path, item['path'])
        size, digest = _digest(path)
        if size != item['size'] or digest != item['sha256']:
            raise ValueError('Source feature output differs from its completed delivery receipt.')
        objects[digest] = (path, size)
    manifest = {'version': 1, 'source_project_id': source_id,
        'checkpoints': {'features': inventory}, 'extras': [],
        'objects': [{'sha256': digest, 'size': size} for digest, (_, size) in sorted(objects.items())]}
    encoded = json.dumps(manifest, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    with TemporaryFile(mode='w+b') as payload:
        with ZipFile(payload, mode='w', compression=ZIP_STORED, allowZip64=True) as archive:
            archive.writestr(RESTORE_MANIFEST_NAME, encoded)
            for digest, (path, size) in objects.items():
                actual = sha256(); total = 0
                with path.open('rb') as reader, archive.open('objects/'+digest, 'w', force_zip64=True) as writer:
                    while chunk := reader.read(CHUNK_SIZE):
                        writer.write(chunk); actual.update(chunk); total += len(chunk)
                if total != size or actual.hexdigest() != digest:
                    raise ValueError('Source feature output changed during transfer preparation.')
        payload.seek(0)
        return project._outputs.request('post', 'restore', artifact_operation=True,
            request_identity={'manifest_sha256': sha256(encoded).hexdigest()},
            headers={'Content-Type': 'application/zip'}, data=payload)
