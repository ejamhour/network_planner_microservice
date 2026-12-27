"""Diagnose an explicitly supplied, parent-to-child installed tree after Graph.solve."""
from collections import Counter
import hashlib
import json

from .baseline_features import enrich_cache, request_key
from .workflow import _save


def installed_paths(result):
    nodes = {n["node_id"]: n for n in result["planned_nodes"]}
    incoming, links = {}, {}
    for edge in result["candidate_edges"]:
        key, src, dst = edge["link_id"], edge["src"], edge["dst"]
        if not key or key in links or dst in incoming or edge["kind"] not in ("internal", "rf"):
            raise ValueError("Expected unique installed link IDs and one parent per child")
        if src not in nodes or dst not in nodes or nodes[dst]["parent"] != src:
            raise ValueError(f"{key}: installed parent differs from solved network")
        incoming[dst] = key
        links[key] = edge
    paths = {}
    for start in nodes:
        current, path = start, []
        while current in incoming:
            key = incoming[current]
            if key in path:
                raise ValueError("Cycle in installed paths")
            path.append(key)
            current = links[key]["src"]
        if nodes[current]["parent"] is not None or not nodes[current]["connected"]:
            raise ValueError("Installed path does not terminate at a POP")
        paths[start] = path
    return links, paths


def _predict_missing(model, edge, nodes, positions, antennas, features):
    record = {"freq_mhz": edge["src_freq_mhz"]}
    request = {"freq_mhz": record["freq_mhz"]}
    for side, end in (("tx", "src"), ("rx", "dst")):
        node = nodes[edge[end]]
        site = node["site_id"]
        request[side] = positions[site]
        request[side + "_ha"] = node.get("height_agl_m", node["mount_height_m"])
        record[side] = dict(name=site, pos=positions[site], ant_height=node.get("height_agl_m", node["mount_height_m"]),
                            pw=node["tx_power_dbm"], ant_gain=antennas[node["antenna_id"]]["gain_dbi"])
    matches = features.get(request_key("local", request)[1:], [])
    if len(matches) != 1:
        return None
    return model.predict(dict(record, features=matches[0]))


def diagnose(job, threshold):
    raw = (job.path / "result.json").read_bytes()
    result = json.loads(raw)
    links, paths = installed_paths(result)
    sites = json.loads((job.path / "compiled_scenario.json").read_bytes())["sites"]
    positions = {s["site_id"]: [s["lat"], s["lon"]] for s in sites}
    measurements = json.loads(job.measurements_path.read_bytes())
    samples, seen = [], set()
    for row in measurements["records"]:
        key = row["link_id"]
        if key not in links or row["id"] in seen:
            raise ValueError(f"{key}: unknown link or duplicate observation ID")
        seen.add(row["id"])
        edge = links[key]
        for side, end in (("tx", "src"), ("rx", "dst")):
            site = edge[end + "_site"]
            if (row[side]["interface_id"] != edge[end] or row[side]["name"] != site
                    or row["request"][side] != positions[site]):
                raise ValueError(f"{key}: inconsistent {side} site, position or interface")
        if edge["kind"] == "rf":
            samples.append(row)
    cache = json.loads(job.features_path.read_bytes())
    if any(entry.get("observations") for entry in cache["entries"]):
        raise ValueError("Expected raw features")
    enriched, _ = enrich_cache(cache, {**measurements, "records": samples})
    _save(job.data_path, enriched)
    from cisei_lib.rf.rssi_model import ExpressionModel
    model = ExpressionModel.load(job.model_path)
    quantity = job._quantity(model.y_expr, model.quantity)
    if threshold is None:
        raise ValueError("Provide a measurement threshold")
    if any("measures" in row and model.y_expr.removeprefix("measures.") in row["measures"] for row in samples):
        report = job.evaluate(threshold=threshold, save=False)
    else:
        report = dict(links=[], categories={}, summary={}, threshold=threshold, quantity=quantity,
                      selected_records=0, excluded_predictions=0,
                      model_sha256=hashlib.sha256(job.model_path.read_bytes()).hexdigest(),
                      data_sha256=hashlib.sha256(job.data_path.read_bytes()).hexdigest())
    features = {}
    for entry in cache["entries"]:
        identity = request_key(entry["source"], entry["request"])[1:]
        features.setdefault(identity, []).append(entry["features"])
    nodes = {n["node_id"]: n for n in result["rpl_nodes"]}
    by_link = {}
    for row in report["links"]:
        by_link.setdefault(row["link_id"], []).append(row)
    rows = {}
    for key, edge in links.items():
        values = by_link.get(key, [])
        category = "internal" if edge["kind"] == "internal" else "unavailable"
        if values:
            category = values[0]["category"] if len(values) == 1 else "multiple"
        prediction = None
        if not values and edge["kind"] == "rf":
            prediction = _predict_missing(model, edge, nodes, positions, result["antennas"], features)
            if prediction is not None:
                good = prediction >= threshold if quantity["better"] == "higher" else prediction <= threshold
                category = "predicted_satisfactory" if good else "review_design"
        rows[key] = dict(prediction_only=prediction, src=edge["src"], dst=edge["dst"], category=category,
                         samples=[{k: v[k] for k in ("id", "predicted", "measured", "residual", "category")}
                                  for v in values])
    report["installed"] = dict(
        links=rows, unit=report.get("quantity", {}).get("unit", "dBm"), skipped_internal_records=len(seen)-len(samples),
        result_sha256=hashlib.sha256(raw).hexdigest(),
        measurements_sha256=hashlib.sha256(job.measurements_path.read_bytes()).hexdigest(),
        paths={node: dict(links=keys, counts=dict(Counter(rows[k]["category"] for k in keys)))
               for node, keys in paths.items()})
    _save(job.path / "evaluation.json", report)
    return report
