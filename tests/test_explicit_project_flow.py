"""The documented SDK lifecycle works with no notebook-specific opener."""
import ast
import json
from pathlib import Path
import shutil

import pytest

from cisei_planning_sdk_v2.errors import SavedArtifactsUnavailable
from test_project_storage import sdk_for, storage
from test_project_runtime import runtime_session


ROOT = Path(__file__).resolve().parents[1]


def test_public_project_calls_in_notebooks():
    for file in (ROOT / "examples_v2/notebooks").glob("v2*.ipynb"):
        notebook = json.loads(file.read_bytes())
        code = "\n".join("".join(c["source"]) for c in notebook["cells"] if c["cell_type"] == "code")
        tree = ast.parse(code)
        assert not any(name in code for name in ("open_example(", "open_source_example(",
                       "open_saved_project(", "open_baseline_example(", "close_project_control(")), file
        calls = [ast.unparse(c.func) for c in ast.walk(tree) if isinstance(c, ast.Call)]
        if file.name.startswith("v2_e08_"):
            assert "BaselineProject" in calls
            continue
        assert "client.open_project" in calls, file
        count = calls.count("client.open_project")
        for method in (".sync", ".validate", ".restore", ".activate"):
            assert sum(c.endswith(method) for c in calls) == count, (file, method)


def test_fresh_then_closed_then_restored(runtime_session, tmp_path):
    _, api, _ = runtime_session
    client = sdk_for(tmp_path / "client", api)
    folder = client.workspace / "projects" / "standard"
    folder.mkdir()
    source = ROOT / "examples_v2/projects/v2_example_4_mesh_basic"
    for name in ("scenario.toml", "nodes.csv", "poles.csv"):
        shutil.copyfile(source / name, folder / name)
    shutil.copytree(source / "metrics", folder / "metrics")
    for repeat in (False, True):
        project = client.open_project(folder)
        project.sync()
        project.validate(raise_on_error=True)
        if not repeat:
            with pytest.raises(SavedArtifactsUnavailable):
                project.restore(require_planning=True)
        project.restore(if_available=True)
        built = project.build(if_needed=True, raise_on_error=True)
        assert bool(built.get("skipped")) == repeat
        project.activate(raise_on_error=True)
        project.close()
