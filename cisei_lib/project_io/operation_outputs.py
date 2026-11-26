"""Immutable operation-file publication, independent of workers and planners.

Call publish while the producing operation still owns its project mutation lock.
Sources are project-relative generated files; snapshots and the publication
journal stay outside the synchronized workspace. This module never plans.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import quote


class OutputUnavailable(FileNotFoundError):
    pass


class OutputIsInput(ValueError):
    """A generated destination has been explicitly promoted to source input."""


def output_path(root, value):
    """Validate portable output names and reject private paths and aliases."""
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError("Invalid output path")
    parts = value.split("/")
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                *(f"LPT{i}" for i in range(1, 10))}
    private = {"scenario.toml", ".session.json", ".project.json", ".sync.sqlite", ".git", ".outputs"}
    for part in parts:
        if (part in {"", ".", ".."} or part[-1:] in {".", " "}
                or any(ord(c) < 32 or c in '<>:"|?*' for c in part)
                or part.split(".")[0].upper() in reserved or part.casefold() in private):
            raise ValueError("Invalid or protected output path")
    root = Path(root).absolute()
    if root.resolve() != root:
        raise ValueError("Output root must not follow aliases")
    result = root.joinpath(*parts)
    if result.resolve() != result or not result.resolve().is_relative_to(root):
        raise ValueError("Output path must not follow aliases")
    return result


class OperationOutputs:
    """Persist manifests and immutable bytes; an existing operation is replayed."""

    def __init__(self, store, identity):
        self.store = store
        store.require_open(identity["project_id"])
        self.project_id = identity["project_id"]
        self.directory = store.root / self.project_id
        self.folder = self.directory / "workspace" / identity["project_path"]
        self.root = self.directory / ".outputs"
        if self.root.is_symlink():
            raise ValueError("Invalid output storage")
        self.root.mkdir(exist_ok=True)

    def _connection(self):
        self.store.require_open(self.project_id)
        if (self.root / "journal.sqlite").is_symlink():
            raise ValueError("Invalid output journal")
        connection = sqlite3.connect(self.root / "journal.sqlite", timeout=30)
        connection.execute("CREATE TABLE IF NOT EXISTS publications (sequence INTEGER PRIMARY KEY AUTOINCREMENT, operation_id TEXT UNIQUE NOT NULL, request TEXT NOT NULL, response TEXT NOT NULL)")
        connection.execute("CREATE TABLE IF NOT EXISTS checkpoints (name TEXT PRIMARY KEY, operation_id TEXT NOT NULL)")
        return connection

    @staticmethod
    def _operation_id(value):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
            raise ValueError("Invalid operation ID")
        return value

    def destination(self, name):
        """Check ownership before a producer writes, not only before publication."""
        path = output_path(self.folder, name)
        database = self.directory / ".sync.sqlite"
        if database.exists():
            connection = sqlite3.connect(database)
            try:
                if connection.execute("SELECT 1 FROM sqlite_master WHERE name='inputs'").fetchone():
                    workspace_name = path.relative_to(self.directory / "workspace").as_posix().casefold()
                    if any(row[0].casefold() == workspace_name for row in connection.execute("SELECT path FROM inputs")):
                        raise OutputIsInput("Generated output must not overwrite a source input")
            finally:
                connection.close()
        return path

    def publish(self, operation_id, request, report, files, *, input_revision, input_hash, requires=(), checkpoint_keys=(), checkpoint_state=None):
        """Snapshot [(path, role, media_type)] and atomically commit its inventory.

        An existing ID/request returns the original publication. Producers must
        check recovery before executing work; this publication helper itself does
        not implement execution dispatch or record in-flight planning.
        """
        self._operation_id(operation_id)
        if (type(input_revision) is not int or input_revision < 0
                or input_hash is not None and (not isinstance(input_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", input_hash))):
            raise ValueError("Invalid operation input identity")
        request_key = json.dumps(request, sort_keys=True, separators=(",", ":"), allow_nan=False)
        connection = self._connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            self.store.require_open(self.project_id)
            previous = connection.execute("SELECT request, response FROM publications WHERE operation_id=?", (operation_id,)).fetchone()
            if previous:
                if previous[0] != request_key:
                    raise ValueError("operation_conflict")
                return json.loads(previous[1])
            dependencies = list(requires)
            dependency_names = {}
            for item in dependencies:
                output_path(self.folder, item["path"])
                match = re.fullmatch(
                    rf"/projects/{self.project_id}/operations/([0-9a-f]{{32}})/files/{re.escape(quote(item['path'], safe='/'))}",
                    item["download_path"])
                saved = connection.execute("SELECT response FROM publications WHERE operation_id=?", (match[1],)).fetchone() if match else None
                if saved is None or item not in json.loads(saved[0])["outputs"]["files"]:
                    raise ValueError("Required output is not a prior published version")
                key = item["path"].casefold()
                if key in dependency_names and dependency_names[key] != item:
                    raise ValueError("Conflicting required output versions")
                dependency_names[key] = item
            descriptors, destinations = [], set()
            with TemporaryDirectory(prefix=".publishing-", dir=self.root) as staging:
                staged = Path(staging)
                for name, role, media_type in files:
                    source = self.destination(name)
                    if name.casefold() in destinations:
                        raise ValueError("Conflicting output path")
                    destinations.add(name.casefold())
                    if not isinstance(role, str) or not role or not source.is_file():
                        raise ValueError("Output must be a generated regular file with a role")
                    target = staged / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    digest, size = sha256(), 0
                    with source.open("rb") as reader, target.open("xb") as writer:
                        while chunk := reader.read(1024 * 1024):
                            writer.write(chunk)
                            digest.update(chunk)
                            size += len(chunk)
                        writer.flush()
                        os.fsync(writer.fileno())
                    descriptors.append(dict(path=name, role=role, size=size, sha256=digest.hexdigest(),
                        media_type=media_type or "application/octet-stream",
                        download_path=f"/projects/{self.project_id}/operations/{operation_id}/files/{quote(name, safe='/')}"))
                    if name.casefold() in dependency_names:
                        raise ValueError("Output conflicts with a required prior destination")
                snapshot = self.root / operation_id
                if snapshot.exists():
                    # Only an uncommitted crash remnant can exist without a journal row.
                    if snapshot.is_symlink() or snapshot.resolve().parent != self.root.resolve():
                        raise ValueError("Invalid snapshot storage")
                    shutil.rmtree(snapshot)
                staged.rename(snapshot)
                cursor = connection.execute("INSERT INTO publications(operation_id, request, response) VALUES (?, ?, '{}')", (operation_id, request_key))
                outputs = dict(version=1, project_id=self.project_id, operation_id=operation_id,
                    sequence=cursor.lastrowid, input_revision=input_revision, input_hash=input_hash,
                    files=descriptors, requires=dependencies)
                if checkpoint_state is not None:
                    outputs["state"] = checkpoint_state
                response = dict(status="OK", kind="json", data=report, outputs=outputs)
                connection.execute("UPDATE publications SET response=? WHERE operation_id=?", (json.dumps(response, allow_nan=False), operation_id))
                for key in checkpoint_keys:
                    connection.execute("INSERT OR REPLACE INTO checkpoints VALUES(?,?)", (key, operation_id))
                connection.commit()
                return response
        finally:
            connection.close()

    def recover(self, operation_id):
        self._operation_id(operation_id)
        connection = self._connection()
        try:
            row = connection.execute("SELECT response FROM publications WHERE operation_id=?", (operation_id,)).fetchone()
        finally:
            connection.close()
        if row is None:
            raise KeyError("operation_not_found")
        return json.loads(row[0])

    def checkpoint(self, name):
        """Read the last publication atomically committed for a checkpoint kind."""
        connection = self._connection()
        try:
            row = connection.execute("SELECT response FROM publications JOIN checkpoints USING(operation_id) WHERE checkpoints.name=?", (name,)).fetchone()
        finally:
            connection.close()
        return json.loads(row[0]) if row else None

    def file_version(self, name, digest):
        """Find an existing immutable download reference for exact saved bytes."""
        output_path(self.folder, name)
        connection = self._connection()
        try:
            row = connection.execute(
                "SELECT file.value FROM publications, json_each(response, '$.outputs.files') AS file "
                "WHERE json_extract(file.value, '$.path')=? AND json_extract(file.value, '$.sha256')=? ORDER BY sequence DESC LIMIT 1",
                (name, digest)).fetchone()
        finally:
            connection.close()
        return json.loads(row[0]) if row else None

    def download(self, operation_id, name):
        response = self.recover(operation_id)
        descriptor = next((item for item in response["outputs"]["files"] if item["path"] == name), None)
        if descriptor is None:
            raise KeyError("operation_file_not_found")
        path = output_path(self.root / operation_id, name)
        if not path.is_file():
            raise OutputUnavailable("output_version_unavailable")
        return path, descriptor
