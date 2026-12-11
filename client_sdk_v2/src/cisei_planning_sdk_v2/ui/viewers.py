"""Read local result artifacts and render portable, read-only HTML.

Inputs are saved JSON files or report dictionaries. Outputs are self-contained
HTML strings/files. These classes never contact a service, compile a scenario,
reconstruct a planner, inspect the feature cache or alter project inputs.
"""
from copy import deepcopy
from html import escape
from importlib.resources import files
import csv
import json
from pathlib import Path

from ..artifacts import write_text_artifact


def _read(source):
    value = json.loads(Path(source).expanduser().read_text(encoding="utf-8")) if isinstance(source, (str, Path)) else source
    if not isinstance(value, dict):
        raise ValueError("Viewer input must be a JSON object or a path to one")
    return value


def _viewer_html(template, data):
    payload = json.dumps(data, ensure_ascii=True, allow_nan=False)
    payload = payload.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    resources = files(__package__)
    document = resources.joinpath(template).read_text(encoding="utf-8")
    for placeholder, filename in (("__EQUIPMENT_SCRIPT__", "_equipment.js"),
                                  ("__REPORT_FIELDS__", "_report_fields.js"),
                                  ("__CELL_SOLUTION__", "_cell_solution.js"),
                                  ("__RANK_LAYOUT__", "_rank_layout.js")):
        if placeholder in document:
            document = document.replace(placeholder, resources.joinpath(filename).read_text(encoding="utf-8"))
    return document.replace("__VIEWER_PAYLOAD__", payload)


def _network(source):
    report = _read(source)
    report = report.get("result", report)
    if not isinstance(report, dict):
        raise ValueError("Viewer input does not contain a saved result object")
    mesh = report.get("mesh_network", {})
    latest = mesh.get("latest_network", report)
    if "rpl_nodes" not in latest or "planned_nodes" not in latest or "planned_edges" not in latest:
        raise ValueError("The artifact has no accepted network records to display")
    for key in ("rpl_nodes", "planned_nodes", "planned_edges"):
        if not isinstance(latest[key], list) or not all(isinstance(row, dict) for row in latest[key]):
            raise ValueError(f"Expected saved record list: {key}")
    # Select drawing data only: never embed construction history, full scenarios
    # or raw feature caches in an exported viewer.
    return deepcopy({
        "nodes": latest["rpl_nodes"], "planned": latest["planned_nodes"],
        "edges": latest["planned_edges"], "candidates": report.get("candidate_edges", []),
        "metrics": report.get("metrics", report.get("metric_edges", [])),
        "counts": latest.get("counts", {}), "phase": mesh.get("phase", "saved result"),
        "batch_status": mesh.get("expansion_status"),
        "repeaters": mesh.get("selected_repeaters", []), "crs": report.get("working_crs"),
        "placements": report.get("antenna_placements", []),
        "antennas": report.get("antennas", latest.get("antennas", {})),
        "attached_equipment": report.get("attached_equipment"),
    })


class NetworkView:
    """Latest locally saved accepted network, independent of server availability.

    Construct from a result/report dictionary, JSON path or Project, or omit the
    source to use the default project. from_project() resolves the saved planner
    checkpoint; it does not select files by modification time.
    Reconstruct the viewer explicitly after newer artifacts have been delivered.
    """
    _template_name = "_viewer.html"

    def __init__(self, source=None, *, title="Latest saved network", attached_equipment=None):
        from .project_sources import resolve_source
        source = resolve_source(source)
        self._payload = {"title": title, "network": _network(source), "proposal": None}
        if attached_equipment is not None:
            if isinstance(attached_equipment, (str, Path)):
                # Presentation-only input for old saved reports. Do not perform
                # project validation or interpret extra equipment attributes.
                with Path(attached_equipment).expanduser().open(encoding="utf-8-sig", newline="") as stream:
                    attached_equipment = list(csv.DictReader(stream))
            if not isinstance(attached_equipment, list) or any(not isinstance(row, dict) or "device_id" not in row for row in attached_equipment):
                raise ValueError("Equipment display records must contain device_id")
            self._payload["network"]["attached_equipment"] = deepcopy(attached_equipment)

    @classmethod
    def from_project(cls, folder=None, **kwargs):
        from .project_sources import project_artifact
        return cls(project_artifact(folder), **kwargs)

    def to_html(self):
        """Render the selected template with safely embedded local snapshot data."""
        return _viewer_html(self._template_name, self._payload)

    def save_html(self, path):
        """Atomically write a separate HTML presentation artifact."""
        path = Path(path).expanduser()
        if path.suffix.lower() not in {".html", ".htm"}:
            raise ValueError("Save a separate .html or .htm file; do not overwrite project data")
        return write_text_artifact(path, self.to_html())

    def _repr_html_(self):
        """Notebook-compatible HTML representation without importing Jupyter."""
        return ('<iframe title="Saved planning viewer" sandbox="allow-scripts" '
                'style="width:100%;height:900px;border:1px solid #d8e2ec;border-radius:10px" '
                f'srcdoc="{escape(self.to_html(), quote=True)}"></iframe>')


class ProposalView(NetworkView):
    """Compare a saved proposal to an explicitly supplied accepted network.

    This is inspection only. Apply/discard remain public SDK operations. The
    current decision can be supplied separately because the immutable proposal
    document does not change when it is applied or discarded.
    """
    def __init__(self, source, *, network, decision=None, title="Saved link proposal", attached_equipment=None):
        super().__init__(network, title=title, attached_equipment=attached_equipment)
        proposal = _read(source)
        if proposal.get("format") != "mesh-link-proposal" or proposal.get("version") != 1:
            raise ValueError("Expected a version 1 saved Mesh link proposal")
        if decision is not None and decision.get("proposal_id") != proposal["proposal_id"]:
            raise ValueError("Decision and proposal identifiers disagree")
        candidate = proposal.get("candidate")
        attempt = (proposal.get("step", {}).get("attempts") or [{}])[0]
        self._payload["proposal"] = deepcopy({
            "id": proposal["proposal_id"], "source": proposal["node_id"], "parent": proposal["parent_id"],
            "state": decision["state"] if decision is not None else "decision not supplied",
            "network": _network(candidate["report"]) if candidate is not None else None,
            "options": proposal.get("effective_options", {}),
            "study": attempt.get("result", {}).get("mesh_search", {}),
            "accepted": attempt.get("accepted"), "total_rank": attempt.get("total_rank"),
        })

    @classmethod
    def from_project(cls, folder, **kwargs):
        folder = Path(folder).expanduser().resolve()
        decision = _read(folder / "outputs/mesh/proposal.json")
        reference = decision.get("artifact")
        if not isinstance(reference, str) or "\\" in reference:
            raise ValueError("No valid current proposal artifact reference")
        target = (folder / reference).resolve()
        if Path(reference).is_absolute() or not target.is_relative_to(folder):
            raise ValueError("Proposal artifact must remain inside the project folder")
        checkpoint = _read(folder / "outputs/planning/checkpoint.json")
        if checkpoint.get("planner") != "mesh":
            raise ValueError("Proposal inspection expects a Mesh project")
        return cls(target, network=folder / "outputs/mesh_preparation.json", decision=decision, **kwargs)
