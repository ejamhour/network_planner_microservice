"""Raw server calls used until the SDK supports placement layer inventories."""
from hashlib import sha256
import json
from zipfile import ZipFile
from cisei_lib.project_io.project_sync import sync_archive, MANIFEST_NAME


def consolidated(project):
    return project.graph._request("post", "antenna_placements/consolidate")


def sync_current(store, project, tmp_path):
    return sync_layers(store, project, tmp_path, {
        "outputs/" + f.name: f.read_bytes()
        for f in (project.path / "outputs").glob("antenna_placements_*.toml")})


def reset_layers(store, project, tmp_path, runtime):
    from test_project_runtime import worker_disconnect
    for f in (project.path / "outputs").glob("antenna_placements_*.toml"):
        f.unlink()
    sync_current(store, project, tmp_path)
    assert project.build()["valid"]
    worker_disconnect(runtime)
    assert project.activate()["valid"]
    assert project.cell.build_candidate_edges()["valid"]


def sync_layers(store, project, tmp_path, layers):
    path = tmp_path / "sync.zip"
    with ZipFile(path, "w") as z:
        def add(name, data):
            key = project.project_path + "/" + name
            z.writestr(key, data)
            return dict(path=key, size=len(data), sha256=sha256(data).hexdigest())
        source = add("scenario.toml", project.scenario_path.read_bytes())
        z.writestr(MANIFEST_NAME, json.dumps(dict(version=1, project_path=project.project_path,
            scenario_file=source["path"], files=[source],
            placement_layers=[add(name, data) for name, data in layers.items()])))
    return sync_archive(store, project.project_id, project._recovery_token, path)
