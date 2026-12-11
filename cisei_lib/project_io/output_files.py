"""Atomic server output writers and streamed content identity checks."""
from .activation_timing import activation_stage
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def file_identity(path):
    size, digest = 0, sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def write_json_output(path, document):
    """Serialize JSON to a temporary file, fsync and atomically replace output."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(document, stream, allow_nan=False, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def verified_published_file(outputs, descriptor):
    """Resolve one authorized immutable version and verify its byte identity."""
    prefix = f"/projects/{outputs.project_id}/operations/"
    reference = descriptor["download_path"]
    if not reference.startswith(prefix):
        raise ValueError("Published file belongs to another project")
    operation_id = reference[len(prefix):].split("/", 1)[0]
    with activation_stage('Resolve published file version'):
        path, actual = outputs.download(operation_id, descriptor["path"])
    with activation_stage('Verify published file bytes'):
        matches = actual == descriptor and file_identity(path) == (descriptor["size"], descriptor["sha256"])
    if not matches:
        raise ValueError("Published file version/size/hash mismatch")
    return path


def read_published_json(outputs, descriptor):
    """Read one exact published JSON version, independently of mutable filenames."""
    with activation_stage('Read published JSON: ' + descriptor['role']):
        path = verified_published_file(outputs, descriptor)
        with activation_stage('Parse JSON'):
            with path.open(encoding="utf-8") as stream:
                return json.load(stream)


def restore_published_file(outputs, descriptor):
    """Repair a mutable generated file from its verified immutable snapshot."""
    source = verified_published_file(outputs, descriptor)
    target = outputs.destination(descriptor["path"])
    if target.is_file() and file_identity(target) == (descriptor["size"], descriptor["sha256"]):
        return
    copy_output_file(source, target)


def copy_output_file(source, target):
    """Copy bytes with bounded memory, fsync and atomic destination replacement."""
    source, target = Path(source), Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with source.open("rb") as reader, NamedTemporaryFile(mode="wb", dir=target.parent, delete=False) as writer:
            temporary = Path(writer.name)
            while chunk := reader.read(1024 * 1024):
                writer.write(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
