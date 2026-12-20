"""Create normal project inputs from a saved installed-network review."""
import json
import os
from pathlib import Path

from .artifacts import write_text_artifact
from .client import PlanningClient
from .output_delivery import _destination


def create_reconfigured_project(source, destination, *, workspace=None):
    """Generate once, or reuse identical inputs without touching checkpoints."""
    if any(not isinstance(n, str) or not n or n in (".", "..") or "/" in n or "\\" in n
           or Path(n).drive for n in (source, destination)):
        raise ValueError("Use project names within the workspace")
    workspace = workspace or os.environ.get("CISEI_EXAMPLES_WORKSPACE")
    if workspace is None:
        roots = [Path.cwd(), Path.cwd().parent, Path.cwd() / "examples_v2"]
        workspace = next((w for w in roots if (w / "projects" / source).is_dir()), None)
        if workspace is None:
            raise FileNotFoundError("Pass the workspace containing the source project")
    client = PlanningClient(workspace=workspace)
    folder = _destination(client.workspace.resolve() / "projects", source)
    target = _destination(client.workspace.resolve() / "projects", destination)
    if target.resolve() == folder:
        raise ValueError("Choose a separate destination project")

    def read(name):
        return _destination(folder, name).read_bytes().decode("utf-8")

    poles = _destination(target, "poles.csv").is_file()
    payload = dict(project=source, result=read("result.json"), evaluation=read("evaluation.json"),
                   compiled=read("compiled_scenario.json"), selection=json.loads(read("reconfiguration.json")),
                   include_poles=poles)
    response = client.session.post(client.base_url + "/calibration/reconfiguration/create-project",
                                   json=payload, timeout=client.timeout)
    if response.status_code == 422:
        raise ValueError(response.json()["detail"])
    response.raise_for_status()
    report = response.json()
    inputs = report["files"]
    if "scenario.toml" not in inputs or set(inputs) - {"scenario.toml", "nodes.csv", "attached_equipment.csv"}:
        raise ValueError("Invalid generated inputs")
    paths = {name: target / name for name in inputs}
    if any(p.is_symlink() or (p.exists() and p.read_bytes() != inputs[k].encode()) for k, p in paths.items()):
        raise ValueError("Destination inputs differ. Choose a new destination to keep the existing project.")
    for name, path in paths.items():
        if not path.exists():
            write_text_artifact(path, inputs[name])
    return report["summary"]
