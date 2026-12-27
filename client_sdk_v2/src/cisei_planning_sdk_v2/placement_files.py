"""Explicit local edits to an existing placement input. No server calls."""
import os
from tempfile import NamedTemporaryFile

import tomlkit

from .output_delivery import _destination


def _paths(project):
    scenario = tomlkit.parse(project.scenario_path.read_text(encoding="utf8"))
    name = scenario.get("files", {}).get("antenna_placements")
    legacy = scenario.get("antenna_placements", {}).get("source")
    if bool(name) == bool(legacy):
        raise ValueError("Declare exactly one placement file in scenario.toml")
    name = str(name or legacy)
    if name.split("/")[0].casefold() in {"outputs", "backups"} or not name.endswith(".toml"):
        raise ValueError("Choose a TOML source outside outputs and backups")
    return _destination(project.path, name), _destination(project.path, "backups/" + name)


def _write(path, content, *, first=False):
    # Publish only complete files. A hard link cannot replace an existing backup.
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = stream.name
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            os.unlink(tmp)
            raise
    try:
        if first:
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _validate(content):
    if not isinstance(tomlkit.parse(content.decode("utf8")).get("placements"), dict):
        raise ValueError("Expected a placements table")


def change_source(project, content=None, *, restore=False):
    with project._outputs._call_lock():
        source, backup = _paths(project)
        if restore:
            original = backup.read_bytes()
            _validate(original)
            _write(source, original)
        else:
            updated = content.encode("utf8")
            _validate(updated)
            original = source.read_bytes()
            if original == updated:
                return source
            if backup.exists():
                _validate(backup.read_bytes())
            else:
                _validate(original)
                backup.parent.mkdir(parents=True, exist_ok=True)
                _write(backup, original, first=True)
            _write(source, updated)
        return source
