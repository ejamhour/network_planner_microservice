"""Resolve standard local artifacts; never contact services or select by mtime."""
from pathlib import Path
from ..context import get_current_project


def project_folder(project=None):
    project = get_current_project() if project is None else project
    return Path(getattr(project, 'path', project)).expanduser()


def project_artifact(project=None, *, artifact=None):
    folder = project_folder(project)
    if artifact is not None:
        return folder / artifact
    import json
    checkpoint = json.loads((folder / 'outputs/planning/checkpoint.json').read_text())
    planner = checkpoint.get('planner')
    if planner == 'mesh':
        return folder / 'outputs/mesh_preparation.json'
    if planner in ('cell', 'graph'):
        return folder / 'result.json'
    raise ValueError('No supported saved planner is available; use from_configuration or supply an explicit artifact.')


def resolve_source(source=None, *, artifact=None):
    if source is None or hasattr(source, 'path'):
        return project_artifact(source, artifact=artifact)
    if isinstance(source, (str, Path)) and Path(source).expanduser().is_dir():
        return project_artifact(source, artifact=artifact)
    return source
