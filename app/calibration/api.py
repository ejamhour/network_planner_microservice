"""Stateless calibration operations with request-local input and output files."""
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from cisei_lib.rf.rssi_model import expression_evaluator
from .expressions import evaluate
from .workflow import Calibration

router = APIRouter(prefix="/calibration", tags=["Calibration"])
FILES = {
    "diagnose": (("features.json", "measurements.json", "model.json", "result.json", "compiled_scenario.json"), "evaluation.json"),
    "enrich": (("features.json", "measurements.json"), "enriched_features.json"),
    "train": (("enriched_features.json",), "model.json"),
    "evaluate": (("enriched_features.json", "model.json"), "evaluation.json"),
    "export": (("model.json",), "metric.toml"),
    "inspect": (("enriched_features.json", "model.json", "evaluation.json"), None),
}


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    recipe: dict
    files: dict[str, str]
    threshold: float | None = None
    units_per_cost: float | None = Field(default=None, gt=0)
    min_abs_error: float | None = Field(default=None, ge=0)
    rssi_threshold_dbm: float | None = None
    required_rssi_dbm: float | None = None
    db_per_cost: float = Field(default=10, gt=0)
    min_abs_error_db: float = Field(default=10, ge=0)
    direction: Literal["both", "below_expected", "above_expected"] = "both"
    limit: int = Field(default=50, gt=0, le=1000)


def run(folder, operation, body):
    inputs, output = FILES[operation]
    if set(body.files) != set(inputs) or body.recipe.get("version") != 1:
        raise ValueError("Invalid input set or recipe version")
    for name in inputs:
        (folder / name).write_bytes(body.files[name].encode())
    recipe = body.recipe
    job = Calibration(folder, recipe)
    def option(value, alias):
        if value is not None and alias is not None:
            raise ValueError("Specify only one value for each calibration option")
        return value if value is not None else alias

    if operation == "diagnose":
        from .installed import diagnose
        report = diagnose(job, option(body.threshold, body.rssi_threshold_dbm))
        return {"report": report, "artifact": job.data_path.read_text(encoding="utf8")}
    elif operation == "enrich":
        report = job.enrich_features()
    elif operation == "train":
        stages = recipe["stages"]
        if not 1 <= len(stages) <= 32:
            raise ValueError("Expected 1 to 32 fitting stages")
        for stage in stages:
            fit = stage["fit"]
            if fit.get("max_iter", 5000) > 50000 or len(fit["learned_terms"]) > 128:
                raise ValueError("Fitting limits exceeded")
        report = job.train()
    elif operation == "evaluate":
        report = job.evaluate(threshold=option(body.threshold, body.rssi_threshold_dbm))
    elif operation == "export":
        job.export_metric(threshold=option(body.threshold, body.required_rssi_dbm),
                          units_per_cost=body.units_per_cost if body.units_per_cost is not None else body.db_per_cost)
        report = {}
    else:
        report = job.divergent_links(min_abs_error_db=body.min_abs_error if body.min_abs_error is not None else body.min_abs_error_db,
                                     direction=body.direction, limit=body.limit)
    return {"report": report, "artifact": (folder / output).read_text(encoding="utf8") if output else None}


@router.post("/{operation}")
def calibrate(operation: Literal["diagnose", "enrich", "train", "evaluate", "export", "inspect"], body: Request):
    token = expression_evaluator.set(evaluate)
    try:
        with TemporaryDirectory() as folder:
            return run(Path(folder), operation, body)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, SyntaxError, ArithmeticError) as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    finally:
        expression_evaluator.reset(token)
