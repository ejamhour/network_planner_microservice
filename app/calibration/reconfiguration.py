"""Validate and preview engineering decisions without editing the installed graph."""
from collections import defaultdict
import hashlib
import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from cisei_lib.planners.shared.input_values import connectivity_rule_issues
from .installed import installed_paths

router = APIRouter(prefix="/calibration", tags=["Installed network"])


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project: str
    result: str
    evaluation: str
    requests: list[dict] = []
    repeater_devices: list[str] = []
    connectivity: list[dict] | None = None
    confirm: bool = False
    expected_source: dict | None = None
    saved: dict | None = None


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _impact(nodes, edges, equipment, requests, repeater_devices):
    children = defaultdict(list)
    for iid, node in nodes.items():
        if node['parent'] is not None:
            children[node['parent']].append(iid)
    removed, subtree = set(), set()
    for request in requests:
        edge = edges[request['link_id']]
        a, b = edge['src'], edge['dst']
        child = a if nodes[a]['parent'] == b else b
        removed.add(request['link_id'])
        if request['mode'] == 'subtree':
            pending = [child]
            while pending:
                iid = pending.pop()
                if iid not in subtree:
                    subtree.add(iid)
                    pending.extend(children[iid])
    removed.update(key for key, edge in edges.items()
                   if edge['src'] in subtree and edge['dst'] in subtree)
    retained = set(edges) - removed
    adjacent = defaultdict(set)
    for key in retained:
        edge = edges[key]
        adjacent[edge['src']].add(edge['dst'])
        adjacent[edge['dst']].add(edge['src'])
    connected, pending = set(), [iid for iid, n in nodes.items() if n['connected']]
    while pending:
        iid = pending.pop()
        if iid not in connected:
            connected.add(iid)
            pending.extend(adjacent[iid] - connected)
    devices = defaultdict(set)
    for iid, node in nodes.items():
        devices[node['device_id']].add(iid)
    protected = {e['device_id'] for e in equipment}
    # Only entire devices in a removed subtree can disappear. A multi-interface
    # device participating in another preserved connection must stay.
    eligible = {device for device, interfaces in devices.items()
                if interfaces <= subtree and not interfaces & connected and device not in protected
                and not any(edges[key]['src'] in interfaces or edges[key]['dst'] in interfaces
                            for key in retained)}
    removable = set(repeater_devices) & eligible
    deleted = {iid for device in removable for iid in devices[device]}
    return {'removed_links': sorted(removed), 'preserved_links': sorted(retained),
            'subtree_interfaces': sorted(subtree),
            'removed_devices': sorted(removable), 'removed_interfaces': sorted(deleted),
            'connected_interfaces': sorted(connected),
            'floating_interfaces': sorted(set(nodes) - connected - deleted),
            'eligible_repeater_devices': sorted(eligible),
            'protected_devices': sorted(protected & {nodes[i]['device_id'] for i in subtree})}


def review(body):
    result = json.loads(body.result)
    diagnosis = json.loads(body.evaluation)["installed"]
    if hashlib.sha256(body.result.encode()).hexdigest() != diagnosis["result_sha256"]:
        raise ValueError("Run diagnosis again for the current solution")
    edges, _ = installed_paths(result)
    nodes = {n["node_id"]: n for n in result["planned_nodes"]}
    equipment = result["attached_equipment"]
    if not isinstance(equipment, list):
        raise ValueError("An attached equipment inventory is required")
    if set(diagnosis["links"]) != set(edges):
        raise ValueError("Diagnosis does not match installed links")
    source = dict(project=body.project, scenario_sha256=result["project_run"]["inputs"]["input_hash"],
                  topology_sha256=_digest([edges, nodes]), equipment_sha256=_digest(equipment))
    if body.expected_source is not None and source != body.expected_source:
        raise ValueError("Source changed. Review again.")
    saved = body.saved
    if saved is not None and body.connectivity is not None:
        raise ValueError("Cannot override connectivity on a saved decision")
    rules = body.connectivity if saved is None else saved.get("connectivity")
    if rules is not None:
        if not isinstance(rules, list):
            raise ValueError("connectivity must be a list of rules")
        for i, rule in enumerate(rules):
            if not isinstance(rule, dict) or any(v is None for v in rule.values()):
                raise ValueError(f"Invalid connectivity[{i}]")
            if issues := connectivity_rule_issues(rule):
                field, message = issues[0]
                raise ValueError(f"connectivity[{i}].{field}: {message}")
    requests = body.requests if saved is None else saved["requests"]
    repeaters = body.repeater_devices if saved is None else saved["remove_devices"]
    if not isinstance(requests, list) or not isinstance(repeaters, list):
        raise ValueError("Invalid review lists")
    seen = set()
    for row in requests:
        key = row["link_id"]
        if (set(row) != {"link_id", "mode"} or key in seen or key not in edges
                or row["mode"] not in ("link", "subtree") or edges[key]["kind"] != "rf"):
            raise ValueError("Select distinct installed RF links and a valid mode")
        seen.add(key)
    impact = _impact(nodes, edges, equipment, requests, repeaters)
    if sorted(repeaters) != impact["removed_devices"]:
        raise ValueError("Only explicitly selected, unprotected subtree repeaters can be removed")
    choices = [dict(link_id=k, src=e["src_site"], dst=e["dst_site"],
                    category=diagnosis["links"][k]["category"])
               for k, e in edges.items() if e["kind"] == "rf"]
    report = dict(source=source, impact=impact, choices=choices,
                  suggestions=[c["link_id"] for c in choices if c["category"] == "review_design"])
    if rules is not None:
        report["connectivity"] = rules
    if body.confirm or saved is not None:
        if not requests or (saved is None and body.expected_source is None):
            raise ValueError("Review a nonempty selection first")
        document = dict(format="cisei-network-reconfiguration", version=2, confirmed=True,
                        source=source, requests=sorted(requests, key=lambda x: x["link_id"]),
                        remove_links=impact["removed_links"], remove_devices=impact["removed_devices"])
        if rules is not None:
            document["connectivity"] = rules
        if saved is not None and _digest(saved) != _digest(document):
            raise ValueError("Saved decision does not match the installed network")
        report["document"] = document
    return report


@router.post("/reconfiguration")
def reconfiguration(body: Review):
    try:
        return review(body)
    except (KeyError, ValueError, TypeError, AttributeError, IndexError) as exc:
        raise HTTPException(422, detail=str(exc)) from exc
