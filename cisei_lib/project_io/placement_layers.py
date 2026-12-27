"""Server-owned working layers. Only these canonical output paths participate."""
from hashlib import sha256
import re

import tomlkit

from .placements.syntax import placement_syntax_issues

PREFIX = "outputs/antenna_placements_"
LEGACY = "outputs/applied_antenna_placements.toml"


def layer_number(name):
    match = re.fullmatch(PREFIX + r"([0-9]+)\.toml", name)
    if match:
        number = int(match[1])
        if number > 0 and name == layer_name(number):
            return number
    raise ValueError(f"Invalid numbered antenna placement path: {name}")


def layer_name(number):
    return f"{PREFIX}{number:03d}.toml"


def layer_paths(folder):
    directory = folder / "outputs"
    if directory.is_symlink():
        raise ValueError("Placement directory cannot be a symlink")
    if (folder / LEGACY).exists():
        raise ValueError(f"Migrate {LEGACY} explicitly before using numbered layers")
    paths = {}
    if directory.exists():
        for path in directory.iterdir():
            name = path.relative_to(folder).as_posix()
            if not name.lower().startswith(PREFIX) or not name.lower().endswith(".toml"):
                continue
            level = layer_number(name)
            if path.is_symlink() or not path.is_file() or level in paths:
                raise ValueError(f"Invalid or duplicate placement layer: {name}")
            paths[level] = path
    return dict(sorted(paths.items()))


def inventory(paths):
    return [{"level": n, "path": layer_name(n), "sha256": sha256(p.read_bytes()).hexdigest()}
            for n, p in paths.items()]


def artifacts(layers):
    return [(item["path"], "placement_layer", "application/toml") for item in layers]


def merge_layers(baseline, paths):
    merged = {key: dict(row) for key, row in (baseline or {}).get("placements", {}).items()}
    for number, path in paths.items():
        doc = tomlkit.parse(path.read_text(encoding="utf8")).unwrap()
        issues = placement_syntax_issues(doc)
        if issues or "placements" not in doc:
            reason = issues[0][1] if issues else "Missing placements table"
            raise ValueError(f"{layer_name(number)}: {reason}")
        for key, fields in doc["placements"].items():
            row = merged.setdefault(key, {})
            if "tilt_deg" in fields or "downtilt_deg" in fields:
                row.pop("tilt_deg", None)
                row.pop("downtilt_deg", None)
            if fields.get("shadow_opposite") is True:
                row.pop("shadow_azimuth_deg", None)
            row.update(fields)
    return {"placements": merged}
