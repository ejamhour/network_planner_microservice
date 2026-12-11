"""Durable execution reservations for artifact-producing project operations.

Reserve before doing work. A published response is authoritative completion;
otherwise a reservation remains running or failed and never silently reruns.
Publication and execution records share one SQLite journal, so concurrent
requests cannot both acquire the same operation identity.
"""
from .activation_timing import activation_stage
from contextlib import contextmanager
import json
import os


@contextmanager
def job_lease(outputs, operation_id):
    """Hold an OS-owned lease; process death releases it without timeout guesses."""
    outputs._operation_id(operation_id)
    directory = outputs.root / "jobs"
    if directory.resolve() != directory:
        raise ValueError("Invalid job lease directory")
    directory.mkdir(exist_ok=True)
    path = directory / f"{operation_id}.lock"
    if path.is_symlink():
        raise ValueError("Invalid job lease")
    with path.open("a+b") as stream:
        if path.stat().st_size == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


class OperationConflict(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__({
            "operation_conflict": "Operation ID belongs to a different request",
            "operation_in_progress": "Operation is already running; recover its status",
            "operation_failed": "Operation failed; recover its report and use a new ID for new work",
        }[code])


class OperationExecution:
    def __init__(self, outputs):
        self.outputs = outputs

    @contextmanager
    def _journal(self):
        connection = self.outputs._connection()
        try:
            with activation_stage('Initialize and lock execution journal'):
                connection.execute("CREATE TABLE IF NOT EXISTS executions (operation_id TEXT PRIMARY KEY, request TEXT NOT NULL, state TEXT NOT NULL, report TEXT)")
                connection.execute("BEGIN IMMEDIATE")
                self.outputs.store.require_open(self.outputs.project_id)
            yield connection
            connection.commit()
        finally:
            connection.close()

    def begin(self, operation_id, request):
        """Return a completed response or reserve the ID; reject concurrent work."""
        self.outputs._operation_id(operation_id)
        key = json.dumps(request, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._journal() as journal:
            saved = journal.execute("SELECT request, response FROM publications WHERE operation_id=?", (operation_id,)).fetchone()
            if saved:
                if saved[0] != key:
                    raise OperationConflict("operation_conflict")
                return json.loads(saved[1])
            existing = journal.execute("SELECT request, state FROM executions WHERE operation_id=?", (operation_id,)).fetchone()
            if existing:
                if existing[0] != key:
                    raise OperationConflict("operation_conflict")
                raise OperationConflict("operation_in_progress" if existing[1] == "running" else "operation_failed")
            journal.execute("INSERT INTO executions VALUES(?, ?, 'running', NULL)", (operation_id, key))
        return None

    def fail(self, operation_id, report):
        """Record sanitized technical failure, without claiming files were delivered."""
        with self._journal() as journal:
            journal.execute("UPDATE executions SET state='failed', report=? WHERE operation_id=?",
                            (json.dumps(report, allow_nan=False), operation_id))

    def progress(self, operation_id, report):
        with self._journal() as journal:
            journal.execute("UPDATE executions SET report=? WHERE operation_id=? AND state='running'",
                            (json.dumps(report, allow_nan=False), operation_id))

    def reconcile_background(self):
        with self._journal() as journal:
            with activation_stage('Find running Mesh operations in journal'):
                ids = [row[0] for row in journal.execute("SELECT e.operation_id FROM executions e WHERE e.state='running' AND json_extract(e.request, '$.mesh_job')=1 AND NOT EXISTS (SELECT 1 FROM publications p WHERE p.operation_id=e.operation_id)")]
        for operation_id in ids:
            self.status(operation_id)

    def status(self, operation_id):
        """Recover status/report only; never dispatch execution or read source files."""
        self.outputs._operation_id(operation_id)
        with self._journal() as journal:
            saved = journal.execute("SELECT response FROM publications WHERE operation_id=?", (operation_id,)).fetchone()
            if saved:
                response = json.loads(saved[0])
                return {**response, "data": {"state": "completed", "report": response["data"]}}
            row = journal.execute("SELECT state, report, request FROM executions WHERE operation_id=?", (operation_id,)).fetchone()
            if row and row[0] == "running" and json.loads(row[2]).get("mesh_job"):
                try:
                    with job_lease(self.outputs, operation_id):
                        report = {"valid": False, "stage": "mesh_operation", "issues": [{
                            "code": "operation_interrupted", "severity": "error",
                            "message": "The worker no longer owns this operation. Continue explicitly from the last saved state."}]}
                        journal.execute("UPDATE executions SET state='failed', report=? WHERE operation_id=?", (json.dumps(report), operation_id))
                        row = ("failed", json.dumps(report), row[2])
                except (BlockingIOError, PermissionError):
                    pass
        if row is None:
            raise KeyError("operation_not_found")
        data = {"state": row[0]}
        if row[1] is not None:
            data["report"] = json.loads(row[1])
        return {"status": "OK", "kind": "json", "data": data}
