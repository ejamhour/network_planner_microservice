"""Public, read-only distribution of curated planning examples."""
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

router = APIRouter(prefix="/examples", tags=["examples"])
EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples"


def _files(root=None) -> list[str]:
    root = EXAMPLES_DIR if root is None else root
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file()
        and not any(part.startswith(".") for part in path.relative_to(root).parts)
        and "__pycache__" not in path.relative_to(root).parts
        and not {"experimental", "preparation_backups", "views", "notebook_backups", "v2_example_1_lte_planning_panel"}.intersection(path.relative_to(root).parts)
        and path.suffix not in {".pyc", ".pyo"}
        and path.resolve().is_relative_to(root.resolve())
    )


@router.get("/manifest.json")
@router.get("")
def examples_manifest():
    """List downloadable files relative to /examples/."""
    return {"files": _files()}



V2_EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples_v2"


@router.get("/v2/manifest.json")
def v2_examples_manifest():
    return {"files": _files(V2_EXAMPLES_DIR)}


@router.get("/v2/{file_path:path}")
def v2_example_file(file_path: str):
    if file_path not in _files(V2_EXAMPLES_DIR):
        raise HTTPException(status_code=404, detail="Unknown v2 example")
    return FileResponse(V2_EXAMPLES_DIR / file_path, filename=Path(file_path).name)


@router.get("/{file_path:path}")
def example_file(file_path: str):
    """Download one curated example; never expose files outside the collection."""
    if file_path not in _files():
        raise HTTPException(status_code=404, detail="Unknown example")
    return FileResponse(EXAMPLES_DIR / file_path, filename=Path(file_path).name)
