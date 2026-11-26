"""Local output-file IO, independent of project compilation and planner logic."""
import json
import os
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_json_artifact(path, data):
    """Stream JSON to an atomic local output file."""
    return _write_artifact(path, lambda stream: json.dump(data, stream, allow_nan=False))


def write_text_artifact(path, text):
    """Atomically save text bytes supplied by a caller, without interpretation."""
    return _write_artifact(path, lambda stream: stream.write(text))


def copy_artifact(source, destination):
    """Make an atomic byte-for-byte copy of an already verified local output."""
    source, destination = Path(source).absolute(), Path(destination).expanduser().absolute()
    if source.resolve() == destination.resolve():
        return destination
    def write(stream):
        with source.open("rb") as reader:
            shutil.copyfileobj(reader, stream, length=1024 * 1024)
    return _write_artifact(destination, write, binary=True)


def _write_artifact(path, writer, *, binary=False):
    path = Path(path).expanduser().absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        options = {} if binary else {"encoding": "utf-8", "newline": ""}
        with NamedTemporaryFile(mode="wb" if binary else "w", dir=path.parent, delete=False, **options) as stream:
            temporary = Path(stream.name)
            writer(stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path
