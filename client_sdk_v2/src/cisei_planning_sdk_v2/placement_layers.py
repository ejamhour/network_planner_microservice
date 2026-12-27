"""Local inventory and explicit promotion of server-resolved placements."""
import os
import re
from pathlib import Path
from uuid import uuid4

import tomlkit

from .placement_files import _write
from .output_delivery import _destination, _digest


def migrate_legacy(folder):
    """Preserve the legacy output before moving its exact bytes to level one."""
    legacy = _destination(folder, "outputs/applied_antenna_placements.toml")
    if not legacy.exists():
        return
    first = legacy.with_name("antenna_placements_001.toml")
    content = legacy.read_bytes()
    if first.exists() and (first.is_symlink() or first.read_bytes() != content):
        raise ValueError("Legacy placements conflict with layer 001. Preserve both and resolve before sync.")
    backup = _destination(folder, f"backups/{uuid4().hex}/outputs/{legacy.name}")
    backup.parent.mkdir(parents=True)
    _write(backup, content, first=True)
    if not first.exists():
        _write(first, content, first=True)
    if legacy.read_bytes() != content or first.read_bytes() != content:
        raise ValueError("Placements changed during migration. Check the legacy and numbered files.")
    legacy.unlink()
    return backup


def layer_files(folder):
    directory = _destination(folder, "outputs")
    if not directory.exists():
        return []
    layers = {}
    for path in directory.iterdir():
        name = path.name.lower()
        if name == "applied_antenna_placements.toml":
            raise ValueError("Migrate the legacy applied placement file before synchronization")
        if not name.startswith("antenna_placements_") or not name.endswith(".toml"):
            continue
        match = re.fullmatch(r"antenna_placements_([0-9]+)\.toml", path.name)
        number = int(match[1]) if match else 0
        if (not number or match[1] != f"{number:03d}" or path.is_symlink()
                or not path.is_file() or path.resolve() != path):
            raise ValueError(f"Invalid placement layer: {path.name}")
        layers[number] = path
    return [layers[n] for n in sorted(layers)]


def _verify(project, report, document):
    from .project_lifecycle import _checked_source, _file_paths
    root = project._client.workspace
    sources = {project.scenario_path}
    for name in _file_paths(document.get("files", {})):
        sources.add(_checked_source(Path(os.path.abspath(project.path / name)), root))
    changed = any(report["input_files"].get(path.relative_to(root).as_posix()) != _digest(path)[1]
                  for path in sources)
    layers = layer_files(project.path)
    actual = [(p.relative_to(project.path).as_posix(), _digest(p)[1]) for p in layers]
    expected = [(r["path"], r["sha256"]) for r in report["placement_layers"]]
    if changed or actual != expected:
        raise ValueError("Local project changed. Sync, build and activate before consolidation.")
    return layers


def _rebuild(project):
    if project.sync().get("skipped"):
        raise ValueError("Synchronization skipped")
    project.build(raise_on_error=True)
    project.activate(raise_on_error=True)


def consolidate(project):
    from .project import _checked
    from .project_lifecycle import _checked_source
    report = _checked(project.preview_placements(), True)
    scenario = _checked_source(project.scenario_path, project.path)
    document = tomlkit.parse(scenario.read_text(encoding="utf8"))
    layers = _verify(project, report, document)
    if not layers:
        return {**report, "skipped": True}
    if document.get("antenna_placements", {}).get("source"):
        raise ValueError("Use [files].antenna_placements before consolidating a legacy source")
    files = document.setdefault("files", {})
    declared = "antenna_placements" in files
    baseline = _destination(project.path, files.get("antenna_placements", "antenna_placements.toml"))
    if not declared and baseline.exists():
        raise FileExistsError(f"Undeclared placement file already exists: {baseline}")
    if baseline in layers or baseline == scenario or baseline.relative_to(project.path).parts[0].lower() == "backups":
        raise ValueError("Invalid placement input destination")
    backup = _destination(project.path, "backups/" + uuid4().hex)
    backup.mkdir(parents=True)
    originals = [scenario, *layers] + ([baseline] if declared else [])
    for path in originals:
        target = backup / path.relative_to(project.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(path.read_bytes())
    if not declared:
        (backup / "baseline-absent").touch()
    _verify(project, report, document)
    if any(_digest(p) != _digest(backup / p.relative_to(project.path)) for p in originals):
        raise ValueError("Files changed during backup")
    try:
        _write(baseline, report["content"].encode(), first=not declared)
        if not declared:
            document["files"]["antenna_placements"] = baseline.name
            _write(scenario, tomlkit.dumps(document).encode())
        for path in layers:
            path.unlink()
        _rebuild(project)
        result = _checked(project.preview_placements(), True)
        if result["placement_layers"] or tomlkit.parse(result["content"]) != tomlkit.parse(report["content"]):
            raise ValueError("Compiled placements differ after consolidation")
    except Exception as error:
        try:
            for path in originals:
                _write(path, (backup / path.relative_to(project.path)).read_bytes())
            if not declared:
                baseline.unlink(missing_ok=True)
            _rebuild(project)
        except Exception as recovery:
            raise RuntimeError(f"Consolidation failed ({error}). Check recovery from {backup}") from recovery
        raise
    return {**result, "backup": str(backup), "local_path": str(baseline)}


def reset_cell_layers(project):
    """Support the former Cell workflow without a server-side reset operation."""
    from .project import _checked
    layers = layer_files(project.path)
    if not layers:
        return {"valid": True, "removed": False}
    report = _checked(project.preview_placements(), True)
    document = tomlkit.parse(project.scenario_path.read_text(encoding="utf8"))
    layers = _verify(project, report, document)
    with project._outputs._journal() as journal:
        delivered = set(journal.execute("SELECT path, hash FROM files WHERE project=?",
                                        (project.project_id,)).fetchall())
    for path in layers:
        digest = _digest(path)[1]
        if (path.relative_to(project.path).as_posix(), digest) not in delivered and not any(
                _digest(saved)[1] == digest for saved in
                project.path.glob("backups/*/outputs/applied_antenna_placements.toml")):
            raise ValueError("Move manually authored placement layers before resetting sector orientations.")
        rows = tomlkit.parse(path.read_text(encoding="utf8"))["placements"]
        if any(set(fields) != {"azimuth_deg"} for fields in rows.values()):
            raise ValueError("Mixed placement changes. Select the layers to move manually.")
    backup = _destination(project.path, "backups/" + uuid4().hex)
    (backup / "outputs").mkdir(parents=True)
    moved = []
    try:
        for path in layers:
            saved = backup / "outputs" / path.name
            path.rename(saved)
            moved.append((path, saved))
        _rebuild(project)
        result = _checked(project.cell.build_candidate_edges(), True)
    except Exception:
        for path, saved in moved:
            if not path.exists():
                saved.rename(path)
        raise
    return {**result, "removed": True, "backup": str(backup)}
