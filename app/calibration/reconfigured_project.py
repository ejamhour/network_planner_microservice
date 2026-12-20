"""Turn a confirmed installed-network decision into ordinary project inputs."""
import csv
from hashlib import sha256
from io import StringIO
import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
import tomlkit

from cisei_lib.planners import PlanningScenario
from .reconfiguration import Review, review

router = APIRouter(prefix="/calibration", tags=["Installed network"])


class Creation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project: str
    result: str
    evaluation: str
    selection: dict
    compiled: str
    include_poles: bool = False


def _csv(rows):
    stream = StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def _clean(value):
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def create_inputs(body):
    report = review(Review(project=body.project, result=body.result, evaluation=body.evaluation,
                           saved=body.selection))
    original = json.loads(body.result)
    if sha256(body.compiled.encode()).hexdigest() != original["project_run"]["parameters"]["compiled_sha256"]:
        raise ValueError("Compiled scenario differs from the installed solution")
    config = json.loads(body.compiled)
    impact = report["impact"]
    removed = set(impact["removed_devices"])
    kept = set(impact["preserved_links"])
    edges = [e for e in config["net"]["candidate_edges"] if e["link_id"] in kept]
    if len(edges) != len(kept):
        raise ValueError("Installed links do not match the compiled scenario")
    rules = report["document"].get("connectivity", config["net"].get("connectivity", []))
    config["net"] = dict(connectivity=rules, candidate_edges=edges)
    for name in ("build_report", "instances", "attachments", "mesh", "files"):
        config.pop(name, None)
    sites = []
    for site in config["sites"]:
        site["devices"] = [d for d in site["devices"] if d["device_id"] not in removed]
        site["interfaces"] = [i for i in site["interfaces"] if i["device_id"] not in removed]
        site.pop("next_hop", None)
        if site["devices"]:
            sites.append(site)
    config["sites"] = sites
    files, roles = {}, {}
    # Only use CSV if profile expansion recreates all surviving devices and interfaces.
    scenario = PlanningScenario.from_config_dict(config)
    try:
        rows = scenario.to_instance_records()
        table = _csv(rows)
        rebuilt = PlanningScenario.from_config_dict({**config, "sites": []})
        rebuilt.add_node_instances(list(csv.DictReader(StringIO(table))), profile_column="device_profile")
        def equipment(sc):
            return [(s["site_id"], s["devices"], s["interfaces"])
                    for s in sc.to_config_dict(include_sites=True)["sites"]]
        if equipment(scenario) == equipment(rebuilt):
            files["nodes.csv"] = table
            roles["nodes"] = "nodes.csv"
            config.pop("sites")
            config["instances"] = dict(format="csv", profile_column="device_profile")
    except ValueError:
        pass  # Multi-device sites retain their full inline definitions.
    if original["attached_equipment"]:
        files["attached_equipment.csv"] = _csv(original["attached_equipment"])
        roles["attached_equipment"] = "attached_equipment.csv"
    if body.include_poles:
        roles["poles"] = "poles.csv"
        config["mesh"] = dict(poles=dict(format="csv", profile_column="device_profile"))
    if roles:
        config["files"] = roles
    files["scenario.toml"] = tomlkit.dumps(_clean(config))
    return dict(files=files, summary=dict(sites=len(sites), preserved_links=len(edges),
                removed_links=len(impact["removed_links"]), removed_devices=sorted(removed),
                floating_interfaces=len(impact["floating_interfaces"])))


@router.post("/reconfiguration/create-project")
def create_project(body: Creation):
    try:
        return create_inputs(body)
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        raise HTTPException(422, str(exc)) from exc
