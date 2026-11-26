"""Project-bound, bounded-memory delivery of opaque server-generated files.

Receipts commit only after every file is verified and installed. A failed save
leaves the operation pending; recovery downloads never dispatch planning work.
No planner configuration or artifact contents are interpreted here.
"""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from uuid import uuid4
import requests
from .errors import ActiveProjectExists


class OutputDeliveryError(OSError):
    """The operation may have finished remotely; its local delivery did not."""
    def __init__(self, operation_id, report, message, *, conflicting_path=None):
        self.operation_id, self.report = operation_id, report
        self.conflicting_path = conflicting_path
        super().__init__(message)


def _destination(root, name):
    if not isinstance(name, str) or not name or "\\" in name:
        raise ValueError("Invalid output path")
    private = {"scenario.toml", ".session.json", ".project.json", ".sync.sqlite", ".git", ".outputs"}
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    for part in name.split("/"):
        if (part in {"", ".", ".."} or part[-1:] in {".", " "}
                or any(ord(c) < 32 or c in '<>:"|?*' for c in part)
                or part.casefold() in private or part.split(".")[0].upper() in reserved):
            raise ValueError("Invalid or protected output path")
    root = root.absolute()
    if root.resolve() != root:
        raise ValueError("Output root follows an alias")
    target = root.joinpath(*name.split("/"))
    if target.resolve() != target or not target.resolve().is_relative_to(root):
        raise ValueError("Output path follows an alias")
    parent = root
    for part in name.split("/"):
        if parent.is_dir() and any(child.name.casefold() == part.casefold() and child.name != part for child in parent.iterdir()):
            raise ValueError("Case-insensitive output collision")
        parent = parent / part
    return target


def _digest(path):
    digest, size = sha256(), 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def _checked_descriptor(project, item):
    name = item["path"]
    _destination(project.path, name)
    if (type(item["size"]) is not int or item["size"] < 0
            or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
            or not isinstance(item["role"], str) or not item["role"]):
        raise ValueError("Invalid output descriptor")
    expected = f"/projects/{project.project_id}/operations/[0-9a-f]{{32}}/files/{re.escape(quote(name, safe='/'))}"
    if not isinstance(item["download_path"], str) or not re.fullmatch(expected, item["download_path"]):
        raise ValueError("Output URL is outside this project")
    return name


class OutputDelivery:
    def __init__(self, project):
        self.project = project

    @contextmanager
    def _journal(self):
        directory = self.project.path / ".outputs"
        if directory.resolve() != directory.absolute():
            raise ValueError("Invalid local output journal")
        directory.mkdir(exist_ok=True)
        database = directory / "delivery.sqlite"
        if database.is_symlink():
            raise ValueError("Invalid local output journal")
        connection = sqlite3.connect(database, timeout=30)
        try:
            connection.execute("CREATE TABLE IF NOT EXISTS operations (project TEXT, id TEXT, request TEXT, response TEXT, complete INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(project,id))")
            connection.execute("CREATE TABLE IF NOT EXISTS files (project TEXT, path TEXT COLLATE NOCASE, size INTEGER, hash TEXT, sequence INTEGER, PRIMARY KEY(project,path))")
            connection.execute("CREATE TABLE IF NOT EXISTS sources (path TEXT COLLATE NOCASE PRIMARY KEY)")
            connection.execute("CREATE TABLE IF NOT EXISTS heads (project TEXT PRIMARY KEY, sequence INTEGER)")
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        finally:
            connection.close()

    def prepare(self, method, path, options):
        """Persist request identity before dispatch; callers reuse this ID on retry."""
        operation_id = uuid4().hex
        request = json.dumps(dict(method=method, path=path, options=options), sort_keys=True, allow_nan=False)
        with self._journal() as journal:
            journal.execute("INSERT INTO operations(project,id,request) VALUES(?,?,?)", (self.project.project_id, operation_id, request))
        return operation_id

    def remember_inputs(self, names):
        """Protect uploaded source paths even if a former output became an input."""
        with self._journal() as journal:
            journal.executemany("INSERT OR IGNORE INTO sources VALUES(?)", ((name,) for name in names))

    def request(self, method, path, *, worker=False, artifact_operation=False, background=False, request_identity=None, **kwargs):
        """Common project transport. Producers opt into pending operation identity."""
        project = self.project
        if project.server_url.rstrip("/") != project._client.base_url:
            raise ValueError("Project belongs to another service")
        headers = {**kwargs.pop("headers", {}), "X-Project-Token": project._recovery_token}
        from contextlib import nullcontext
        with self._call_lock() if artifact_operation else nullcontext():
            operation_id = self.prepare(method, path, kwargs if request_identity is None else request_identity) if artifact_operation else None
            if operation_id:
                headers["X-Operation-ID"] = operation_id
            dispatch = project._client._worker_request if worker else project._client._request
            try:
                envelope = dispatch(method, f"/projects/{project.project_id}/{path.lstrip('/')}", headers=headers, **kwargs)
            except OSError as exc:
                rejected_conflict = False
                if isinstance(exc, requests.HTTPError) and exc.response is not None and exc.response.status_code == 409:
                    try:
                        rejected_conflict = exc.response.json().get("detail", {}).get("code") in {
                            "proposal_decision_required", "project_busy", "project_not_active",
                            "active_project_outdated", "active_compiled_outdated"}
                    except (ValueError, AttributeError):
                        pass
                if (isinstance(exc, ActiveProjectExists) or
                        rejected_conflict or
                        isinstance(exc, requests.HTTPError) and exc.response is not None
                        and exc.response.status_code in {400, 401, 403, 404, 405, 415, 422}):
                    if operation_id is not None:
                        with self._journal() as journal:
                            journal.execute("UPDATE operations SET complete=1, response=? WHERE project=? AND id=?",
                                (json.dumps({"rejected": True, "status_code": exc.response.status_code if exc.response is not None else 409}), project.project_id, operation_id))
                    raise
                if operation_id is None:
                    raise
                raise OutputDeliveryError(operation_id, None, "Operation response unavailable; recover by operation ID") from exc
            if background and "outputs" not in envelope:
                acknowledgement = envelope.get("data", {})
                if (operation_id is None or acknowledgement.get("operation_id") != operation_id
                        or acknowledgement.get("state") != "running"
                        or acknowledgement.get("status_path") != f"/projects/{project.project_id}/operations/{operation_id}"):
                    raise OutputDeliveryError(operation_id, acknowledgement,
                        "Invalid scheduling acknowledgement; recover by operation ID")
                return acknowledgement
            return self.receive(envelope, operation_id=operation_id)

    @contextmanager
    def _call_lock(self):
        """Serialize artifact-producing calls across handles and local processes."""
        with self._journal():
            pass
        database = self.project.path / ".outputs" / "calls.sqlite"
        if database.is_symlink():
            raise ValueError("Invalid local call lock")
        connection = sqlite3.connect(database, timeout=30)
        try:
            connection.execute("CREATE TABLE IF NOT EXISTS lock (id INTEGER)")
            connection.execute("BEGIN IMMEDIATE")
            yield
        finally:
            connection.rollback()
            connection.close()

    def receive(self, envelope, *, operation_id=None):
        outputs = envelope.get("outputs")
        if outputs is None:
            if operation_id is not None:
                raise OutputDeliveryError(operation_id, envelope.get("data"), "Operation omitted its output inventory")
            return envelope["data"]
        report = envelope.get("data")
        try:
            self._receive(envelope, operation_id)
        except OutputDeliveryError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error) as exc:
            raise OutputDeliveryError(operation_id or (outputs.get("operation_id") if isinstance(outputs, dict) else None), report,
                                      "Output delivery failed; recover the operation before continuing") from exc
        return report

    def _receive(self, envelope, expected_id):
        project, outputs = self.project, envelope["outputs"]
        operation_id = outputs["operation_id"]
        if (type(outputs["version"]) is not int or outputs["version"] != 1
                or outputs["project_id"] != project.project_id
                or not re.fullmatch(r"[0-9a-f]{32}", operation_id)
                or expected_id is not None and operation_id != expected_id
                or type(outputs["sequence"]) is not int or outputs["sequence"] < 1
                or type(outputs["input_revision"]) is not int or outputs["input_revision"] < 0
                or outputs["input_hash"] is not None and not re.fullmatch(r"[0-9a-f]{64}", outputs["input_hash"])):
            raise ValueError("Invalid output identity or protocol")
        if not isinstance(outputs["files"], list) or not isinstance(outputs.get("requires", []), list):
            raise ValueError("Invalid output file inventory")
        descriptors = {}
        for item in outputs["files"] + outputs.get("requires", []):
            name = _checked_descriptor(project, item)
            key = name.casefold()
            if key in descriptors and descriptors[key] != item:
                raise ValueError("Conflicting output destinations")
            descriptors[key] = item
        with self._journal() as journal:
            journal.execute("INSERT INTO operations(project,id,response) VALUES(?,?,?) ON CONFLICT(project,id) DO UPDATE SET response=excluded.response, complete=0",
                            (project.project_id, operation_id, json.dumps(envelope, allow_nan=False)))
        # Persist pending inventory separately from completion, including on disk failure.
        with self._journal() as journal:
            row = journal.execute("SELECT sequence FROM heads WHERE project=?", (project.project_id,)).fetchone()
            latest = row[0] if row else 0
            if outputs["sequence"] < latest:
                raise ValueError("An older operation cannot replace the current checkpoint")
            if outputs.get("state", {}).get("applied_placements_removed") is True:
                name = "outputs/applied_antenna_placements.toml"
                if name in descriptors or not any(item["role"] == "compiled_scenario" for item in outputs["files"]):
                    raise ValueError("Invalid applied placements removal")
                target = _destination(project.path, name)
                owned = journal.execute("SELECT size, hash FROM files WHERE path=?", (name,)).fetchall()
                if target.exists() and (_digest(target) not in owned or journal.execute(
                        "SELECT 1 FROM sources WHERE path=?", (name,)).fetchone()):
                    raise ValueError("Refusing to remove an unowned or edited placement file")
            for item in descriptors.values():
                target = _destination(project.path, item["path"])
                if journal.execute("SELECT 1 FROM sources WHERE path=?", (item["path"],)).fetchone():
                    raise ValueError("Refusing to overwrite a source input")
                owned = journal.execute("SELECT path FROM files WHERE project=? AND path=?", (project.project_id, item["path"])).fetchone()
                if owned and owned[0] != item["path"]:
                    raise ValueError("Case-insensitive output collision")
                matching = target.is_file() and _digest(target) == (item["size"], item["sha256"])
                if not matching:
                    if target.exists() and not owned:
                        old = journal.execute("SELECT size, hash FROM files WHERE path=?", (item["path"],)).fetchall()
                        if _digest(target) not in old:
                            raise OutputDeliveryError(operation_id, envelope["data"],
                                "An existing local file blocked delivery", conflicting_path=item["path"])
                    self._download(item, target)
                journal.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,?,?)", (project.project_id, item["path"], item["size"], item["sha256"], outputs["sequence"]))
            if outputs.get("state", {}).get("applied_placements_removed") is True:
                target = _destination(project.path, "outputs/applied_antenna_placements.toml")
                target.unlink(missing_ok=True)
                journal.execute("DELETE FROM files WHERE project=? AND path=?",
                                (project.project_id, "outputs/applied_antenna_placements.toml"))
            journal.execute("UPDATE operations SET complete=1 WHERE project=? AND id=?", (project.project_id, operation_id))
            journal.execute("INSERT OR REPLACE INTO heads VALUES(?,?)", (project.project_id, outputs["sequence"]))

    def save_artifact(self, item, path=None):
        """Explicit exact-byte copy of one saved file, without rolling back a checkpoint."""
        name = _checked_descriptor(self.project, item)
        destination = _destination(self.project.path, name) if path is None else Path(path).expanduser().absolute()
        with self._call_lock():
            with self._journal() as journal:
                if path is None and journal.execute("SELECT 1 FROM sources WHERE path=?", (name,)).fetchone():
                    raise ValueError("Refusing to overwrite a source input")
            if not destination.is_file() or _digest(destination) != (item["size"], item["sha256"]):
                self._download(item, destination)
            if path is None:
                with self._journal() as journal:
                    row = journal.execute("SELECT sequence FROM heads WHERE project=?", (self.project.project_id,)).fetchone()
                    journal.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,?,?)",
                        (self.project.project_id, name, item["size"], item["sha256"], row[0] if row else 0))
        return destination

    def _download(self, item, target):
        project = self.project
        if project.server_url.rstrip("/") != project._client.base_url:
            raise ValueError("Project belongs to another service")
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with project._client.session.request("get", project.server_url.rstrip("/") + item["download_path"],
                    headers={"X-Project-Token": project._recovery_token}, timeout=project._client.timeout,
                    stream=True, allow_redirects=False) as response:
                response.raise_for_status()
                if response.status_code != 200:
                    raise ValueError("Output download must return HTTP 200")
                digest, size = sha256(), 0
                with NamedTemporaryFile(mode="wb", dir=target.parent, delete=False) as stream:
                    temporary = Path(stream.name)
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        size += len(chunk)
                        if size > item["size"]:
                            raise ValueError("Output exceeds advertised size")
                        stream.write(chunk)
                        digest.update(chunk)
                    if (size, digest.hexdigest()) != (item["size"], item["sha256"]):
                        raise ValueError("Output size/hash mismatch")
                    stream.flush()
                    os.fsync(stream.fileno())
                _destination(project.path, item["path"])
                os.replace(temporary, target)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def recover(self, operation_id):
        """Retrieve the recorded report and retry file delivery, never planning."""
        if not re.fullmatch(r"[0-9a-f]{32}", operation_id):
            raise ValueError("Invalid operation ID")
        if self.project.server_url.rstrip("/") != self.project._client.base_url:
            raise ValueError("Project belongs to another service")
        with self._call_lock():
            envelope = self.project._client._request("get",
                f"/projects/{self.project.project_id}/operations/{operation_id}",
                headers={"X-Project-Token": self.project._recovery_token})
            if envelope["data"]["state"] == "running":
                return envelope["data"]
            if envelope["data"]["state"] == "failed" and "outputs" not in envelope:
                # Technical failure before publication: no checkpoint to install
                # and no permission to treat this as a successful build/delivery.
                with self._journal() as journal:
                    journal.execute("UPDATE operations SET complete=1, response=? WHERE project=? AND id=?",
                        (json.dumps(envelope), self.project.project_id, operation_id))
                return envelope["data"]["report"]
            report = envelope["data"]["report"]
            return self.receive({**envelope, "data": report}, operation_id=operation_id)
