"""Local project recovery metadata and noninteractive hub-level project opening.

This is independent of the legacy scenario-loading path. Opening creates/resumes
storage only. The separate sync() operation uploads files without compiling or
planning.
"""
from dataclasses import dataclass, field
from functools import cached_property
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import requests

from .planners import GraphPlanning, CellPlanning, MeshPlanning



class ProjectChoiceRequired(ValueError):
    """Legacy exception retained for callers of earlier SDK versions."""
    choices = ("resume", "new")

    def __init__(self, project_id, server_url, *, closed=False):
        self.project_id, self.server_url = project_id, server_url
        if closed:
            self.choices = ("new",)
            super().__init__(f"This folder belongs to explicitly closed project {project_id}. Choose mode='new', sync inputs and restore saved artifacts.")
            return
        super().__init__(f"This folder has saved metadata for remote project {project_id} at {server_url}. Choose mode='resume' or mode='new'.")


class ProjectMetadataSaveError(OSError):
    """Recovery data is available explicitly, never printed in the message."""
    def __init__(self, recovery_metadata):
        self.recovery_metadata = recovery_metadata
        super().__init__("Remote project opened, but .session.json could not be saved. Recovery metadata is available on this exception.")


@dataclass
class Project:
    path: Path
    project_id: str
    server_url: str
    project_path: str
    created_at: str
    resumed: bool
    _recovery_token: str = field(repr=False)
    _client: object = field(repr=False)
    sync_report: dict | None = field(default=None, repr=False)

    @property
    def scenario_path(self):
        return self.path / "scenario.toml"

    @cached_property
    def _outputs(self):
        from .output_delivery import OutputDelivery
        return OutputDelivery(self)

    def workspace_path(self, relative_path):
        """Locate an authoring input or destination relative to this project’s workspace."""
        from .output_delivery import _destination
        return _destination(self._client.workspace, relative_path)

    def recover_operation(self, operation_id):
        """Retry delivery of a recorded operation without rerunning its planner."""
        return self._outputs.recover(operation_id)

    def sync(self, *, files=None):
        """Explicitly upload inputs without validation, compilation or planning."""
        from .project_lifecycle import sync_project
        return sync_project(self, files=files)

    def validate(self, *, raise_on_error=False):
        """Check uploaded syntax and return its report, including blocking issues.

        Does not sync local changes or compile. Inspect report['valid'] and
        report['issues']; transport/authentication failures remain exceptions.
        """
        return _checked(self._outputs.request("post", "validate"), raise_on_error)

    def restore(self, *, source_project_id=None, archive=None, if_available=False,
                require_planning=False, features_from=None):
        """Restore after sync. Optional recovery permits a fresh build.

        require_planning requires a saved planning state, including when resuming.
        features_from seeds only the raw cache when no local checkpoint exists.
        """
        from .project_lifecycle import restore_project, restore_after_sync
        if if_available or require_planning or features_from is not None:
            if source_project_id is not None or archive is not None or (if_available and require_planning):
                raise ValueError("Choose one restoration policy")
            if features_from is not None and not if_available:
                raise ValueError("Feature seeding requires if_available=True")
            return restore_after_sync(self, require_planning=require_planning, features_from=features_from)
        return restore_project(self, source_project_id=source_project_id, archive=archive)

    def restore_features_from(self, source):
        """Transfer verified raw feature outputs from another local Project handle.

        Destination must be newly synchronized without generated state. No source
        topology, compilation, solution or credentials are copied. Server validates
        cache semantics through the normal restore protocol.
        """
        from .project_lifecycle import restore_features_from
        return restore_features_from(self, source)

    def status(self, *, include_runtime=True):
        """Inspect storage and, when already connected, this worker's prerequisites."""
        return self._outputs.request("get", "status", worker=include_runtime and self._client.user_id is not None)


    def build(self, *, if_needed=False, raise_on_error=False):
        """Compile uploaded inputs remotely; return errors/warnings as report data.

        No implicit upload or planning. Failed builds preserve the previous
        compiled artifact. Success verifies/saves compiled_scenario.json locally
        before returning. Transfer failure raises OutputDeliveryError carrying
        the operation ID; recover_operation retries delivery without compiling.
        """
        if if_needed:
            if self.status(include_runtime=False)["operations"]["activate"]["ready"]:
                return {"valid": True, "skipped": True}
            from .project_lifecycle import backup_generated_outputs
            backup_generated_outputs(self.path)
        return _checked(self._outputs.request("post", "build", artifact_operation=True), raise_on_error)

    def activate(self, *, debug=None, raise_on_error=False):
        """Load the latest build, reusing the active project only while its compilation is current."""
        from .context import context_for
        debug = context_for(self).debug if debug is None else debug
        options = {'params': {'debug': 'true'}} if debug else {}
        report = self._outputs.request("post", "activate", worker=True, **options)
        self.activation_timings = report.get('activation_timings')
        return _checked(report, raise_on_error)

    def close(self):
        """Verify saved local files, release resources and delete server storage."""
        from .project_lifecycle import close_project
        return close_project(self)

    @cached_property
    def graph(self):
        """Static Graph planning interface; accessing it performs no API call."""
        return GraphPlanning(self)

    def update_placement_source(self, content):
        """Write accepted TOML locally, preserving the first original in backups/."""
        from .placement_files import change_source
        return change_source(self, content)

    def restore_placement_source(self):
        """Restore the original local placement file without consuming its backup."""
        from .placement_files import change_source
        return change_source(self, restore=True)

    def preview_placements(self):
        """Request the current merged placement TOML without modifying files."""
        return self._outputs.request("post", "antenna_placements/consolidate", worker=True)

    def consolidate_placements(self):
        """Back up and promote all synchronized layers, rebuild and verify."""
        from .placement_layers import consolidate
        return consolidate(self)

    @cached_property
    def cell(self):
        """Cell planning interface, separate from project lifecycle."""
        return CellPlanning(self)

    @cached_property
    def mesh(self):
        """Mesh planning interface; owns expansion, execution and link proposals."""
        return MeshPlanning(self)


def _checked(report, raise_on_error):
    if raise_on_error and report.get("valid") is False:
        from .errors import StaleAntennaProposal
        for issue in report.get("issues", []):
            code = issue.get("code")
            if code in ("stale_directional_proposal", "stale_omni_proposal"):
                family = "directional" if code == "stale_directional_proposal" else "omni"
                raise StaleAntennaProposal(
                    f"The project changed. Run tune_{family}_antennas() again "
                    "and review the new proposal before applying it."
                )
        raise ValueError("; ".join(i.get("message", str(i)) for i in report.get("issues", []))
                         or "Project operation failed")
    return report


def open_project(client, folder, *, mode=None):
    """Create/resume a remote directory associated with a local project folder.

    By default resume an open session and create storage for a closed or new project. A failed
    resume never creates another project. A new project preserves prior recovery
    records in the same private session file rather than orphaning them locally.
    """
    if mode not in {None, "resume", "new"}:
        raise ValueError("mode must be 'resume' or 'new'")
    projects_root = (client.workspace / "projects").resolve()
    candidate = Path(folder).expanduser().resolve()
    if not candidate.is_relative_to(projects_root):
        raise ValueError("Project must be inside the workspace projects directory")
    candidate.mkdir(parents=True, exist_ok=True)
    session_path = candidate / ".session.json"
    if session_path.is_symlink():
        raise ValueError(".session.json must not be a symbolic link")
    existing = None
    if session_path.exists():
        existing = json.loads(session_path.read_text(encoding="utf-8"))
        required = ("server_url", "project_id", "project_path", "recovery_token")
        if (not isinstance(existing, dict) or existing.get("version") != 1
                or any(not isinstance(existing.get(key), str) or not existing[key] for key in required)
                or not re.fullmatch(r"[0-9a-f]{32}", existing.get("project_id", ""))
                or not isinstance(existing.get("previous_projects", []), list)):
            raise ValueError("Invalid .session.json recovery metadata")
    if existing is not None and mode is None:
        mode = "new" if existing.get("state") == "closed" else "resume"
    if mode == "resume":
        if existing is None:
            raise FileNotFoundError("No .session.json to resume; choose mode='new' to create a project")
        if existing.get("state") == "closed":
            raise FileNotFoundError("Project was explicitly closed. Choose mode='new', sync inputs and restore saved artifacts.")
        if existing["server_url"].rstrip("/") != client.base_url:
            raise ValueError("Saved project belongs to another server; its recovery credential was not sent")
        try:
            data = client._request(
                "post", f"/projects/{existing['project_id']}/resume",
                headers={"X-Project-Token": existing["recovery_token"]}, allow_redirects=False,
            )["data"]
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                raise FileNotFoundError("Remote project no longer exists. No replacement was created; choose mode='new' explicitly.") from exc
            raise
        if data["project_id"] != existing["project_id"] or data["project_path"] != existing["project_path"]:
            raise ValueError("Server returned a different project identity")
        metadata = dict(existing)
        metadata.update(data)
    else:
        relative = candidate.relative_to(client.workspace).as_posix()
        data = client._request("post", "/projects",
                               json={"project_path": relative}, allow_redirects=False)["data"]
        metadata = {"version": 1, "server_url": client.base_url, **data}
        if existing is not None:
            previous = list(existing.get("previous_projects", []))
            previous.append({key: value for key, value in existing.items() if key != "previous_projects"})
            metadata["previous_projects"] = previous
    try:
        _save_session(session_path, metadata)
    except OSError as exc:
        raise ProjectMetadataSaveError(metadata) from exc
    handle = Project(candidate, metadata["project_id"], client.base_url,
                           metadata["project_path"], metadata["created_at"], mode == "resume",
                           metadata["recovery_token"], client)
    client.project = handle
    from .context import _set_current_project
    _set_current_project(handle)
    return handle


def _save_session(path, metadata):
    """Replace recovery metadata atomically using a private temporary file."""
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=".session-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(metadata, stream, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
