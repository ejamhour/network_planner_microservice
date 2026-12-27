"""Stage a generated-artifact archive without treating it as input sync.

Only uncompressed regular object files and a manifest are accepted. Logical
paths are validated separately; ZIP names are content hashes, never OS paths.
The caller owns restore semantics, input matching and publication.
"""
from hashlib import sha256
import json
from pathlib import Path
import re
import stat
from zipfile import ZIP_STORED, ZipFile, BadZipFile

from .operation_outputs import output_path

MANIFEST = ".restore-manifest.json"
ROLES = {"compiled_scenario", "planning_checkpoint", "feature_cache", "feature_cache_index", "mesh_preparation", "placements", "result", "mesh_proposal", "mesh_proposal_state", "applied_placements", "placement_layer"}


class RestoreInputError(ValueError):
    def __init__(self, code, message, file=MANIFEST):
        self.code, self.file = code, file
        super().__init__(message)


def descriptors(inventory):
    return inventory["files"] + inventory.get("requires", [])


def stage_restore_archive(payload, folder):
    try:
        with ZipFile(payload) as archive:
            members = archive.infolist()
            names = [member.filename for member in members]
            if len(set(names)) != len(names) or names.count(MANIFEST) != 1:
                raise ValueError("Restore archive requires unique object paths and one manifest")
            for member in members:
                if member.is_dir() or member.compress_type != ZIP_STORED or member.flag_bits & 1 or stat.S_ISLNK(member.external_attr >> 16):
                    raise ValueError("Restore accepts only uncompressed regular files")
            encoded = archive.read(MANIFEST)
            manifest = json.loads(encoded)
            if type(manifest["version"]) is not int or manifest["version"] != 1 or not re.fullmatch(r"[0-9a-f]{32}", manifest["source_project_id"]):
                raise ValueError("Unsupported restore manifest identity/version")
            if set(manifest["checkpoints"]) - {"compiled", "features", "planning"}:
                raise ValueError("Unknown restore checkpoint kind")
            for inventory in manifest["checkpoints"].values():
                if (type(inventory["version"]) is not int or inventory["version"] != 1 or inventory["project_id"] != manifest["source_project_id"]
                        or not re.fullmatch(r"[0-9a-f]{32}", inventory["operation_id"])
                        or type(inventory["sequence"]) is not int or inventory["sequence"] < 1
                        or type(inventory["input_revision"]) is not int or inventory["input_revision"] < 0
                        or inventory["input_hash"] is not None and not re.fullmatch(r"[0-9a-f]{64}", inventory["input_hash"])):
                    raise ValueError("Invalid saved checkpoint identity")
                seen = {}
                for item in descriptors(inventory):
                    _validate_descriptor(item, folder)
                    if item["path"].casefold() in seen and seen[item["path"].casefold()] != item:
                        raise ValueError("Conflicting saved artifact paths")
                    seen[item["path"].casefold()] = item
            for extra in manifest["extras"]:
                _validate_descriptor(extra["file"], folder)
                if extra["file"]["role"] not in {"placements", "result", "mesh_preparation", "mesh_proposal", "mesh_proposal_state"}:
                    raise ValueError("Unsupported standalone restore output")
                if type(extra["input_revision"]) is not int or extra["input_revision"] < 0 or extra["input_hash"] is not None and not re.fullmatch(r"[0-9a-f]{64}", extra["input_hash"]):
                    raise ValueError("Invalid standalone output provenance")
            objects = {item["sha256"]: item["size"] for item in manifest["objects"]}
            if len(objects) != len(manifest["objects"]) or set(names) != {MANIFEST, *("objects/" + digest for digest in objects)}:
                raise ValueError("Restore objects must match the manifest exactly")
            for digest, size in objects.items():
                if not re.fullmatch(r"[0-9a-f]{64}", digest) or type(size) is not int or size < 0:
                    raise ValueError("Invalid restore object identity")
                member = archive.getinfo("objects/" + digest)
                if member.file_size != size:
                    raise ValueError("Restore object size mismatch")
                actual = sha256()
                with archive.open(member) as reader, (folder / digest).open("xb") as writer:
                    while chunk := reader.read(1024 * 1024):
                        writer.write(chunk)
                        actual.update(chunk)
                if actual.hexdigest() != digest:
                    raise ValueError("Restore object SHA-256 mismatch")
        canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        return manifest, sha256(canonical).hexdigest()
    except (BadZipFile, KeyError, TypeError, ValueError) as exc:
        raise RestoreInputError("invalid_restore_archive", "Invalid restoration archive or manifest") from exc


def _validate_descriptor(item, folder):
    output_path(folder, item["path"])
    if item["role"] not in ROLES or type(item["size"]) is not int or item["size"] < 0 or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"]):
        raise ValueError("Invalid saved artifact descriptor")
    expected = {"compiled_scenario": {"compiled_scenario.json"}, "planning_checkpoint": {"outputs/planning/checkpoint.json"},
        "feature_cache_index": {"outputs/features/index.json"}, "result": {"result.json"},
        "mesh_preparation": {"outputs/mesh_preparation.json"},
        "placements": {"outputs/antenna_placements.toml", "outputs/planning/antenna_placements.toml"},
        "applied_placements": {"outputs/applied_antenna_placements.toml"},
        "mesh_proposal_state": {"outputs/mesh/proposal.json"}}
    if item["role"] == "placement_layer":
        from .placement_layers import layer_number
        layer_number(item["path"])
    elif item["role"] == "feature_cache":
        if not re.fullmatch(r"outputs/features/[0-9a-f]{32}/[0-9]+-[0-9]+\.json", item["path"]):
            raise ValueError("Invalid feature chunk path")
    elif item["role"] == "mesh_proposal":
        if not re.fullmatch(r"outputs/mesh/proposals/[0-9a-f]{32}/proposal\.json", item["path"]):
            raise ValueError("Invalid proposal artifact path")
    elif item["path"] not in expected[item["role"]]:
        raise ValueError("Saved artifact role/path mismatch")


def artifact_object(folder, descriptor):
    path = Path(folder) / descriptor["sha256"]
    if not path.is_file() or path.stat().st_size != descriptor["size"]:
        raise RestoreInputError("saved_artifact_missing", "Saved artifact is missing or no longer matches its completed delivery record", descriptor["path"])
    return path
