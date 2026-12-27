"""Independent boresight proposals for directed interface pairs."""
from dataclasses import replace
from math import degrees, isfinite

from .neighbors import installed_rf_neighbors


def installed_directional_targets(graph):
    """Count distinct installed RF peers per active interface in either direction."""
    nodes, peers = installed_rf_neighbors(graph)
    return {
        source: next(iter(neighbors))
        for source, neighbors in peers.items()
        if len(neighbors) == 1
        and graph.antenna_catalog[nodes[source].extra["antenna_id"]].kind in {"directional", "yagi"}
    }


def _cached_angle(graph, source, peer):
    for pair, sign in [((source, peer), 1), ((peer, source), -1)]:
        record = graph.edge_features.get(pair, {})
        angle = record.get("features", {}).get("tx_rx_elevation_angle_rad")
        if angle is not None and isfinite(float(angle)):
            return sign * degrees(float(angle))
    return None


async def directional_proposal(graph, *, targets, adjust_downtilt, geo):
    """Resolve geometry on the server. Return changes to selected sources only."""
    if targets is None:
        targets = installed_directional_targets(graph)
    if not targets:
        raise ValueError("No directional targets. Specify source and peer interface IDs.")
    nodes = {n.node_id: n for n in graph.rpl_nodes}
    pairs, need_terrain = [], set()
    for source, peer in targets.items():
        if source not in nodes or peer not in nodes:
            raise ValueError(f"Unknown or disabled interface: {source} -> {peer}")
        a, b = nodes[source], nodes[peer]
        if any(n.extra.get("medium", "rf") != "rf" for n in (a, b)) or not graph._compatible(a, b):
            raise ValueError(f"Incompatible RF interfaces: {source} -> {peer}")
        antenna = graph.antenna_catalog[a.extra["antenna_id"]]
        if antenna.kind not in {"directional", "yagi"}:
            raise ValueError(f"Expected a directional antenna on {source}")
        if a.pos_utm is None or b.pos_utm is None or tuple(a.pos_utm) == tuple(b.pos_utm):
            raise ValueError(f"Undefined azimuth: {source} -> {peer}")
        sites = (a.extra["site_id"], b.extra["site_id"])
        angle = None
        if adjust_downtilt:
            if all(graph.nodes[s].site.terrain_elevation_m is None for s in sites):
                angle = _cached_angle(graph, source, peer)
            if angle is None:
                if any(n.extra.get("height_agl_m") is None for n in (a, b)):
                    raise ValueError(f"Missing mount height: {source} -> {peer}")
                need_terrain.update(sites)
        pairs.append((a, b, angle))

    terrain = await graph.terrain_elevations(geo, sorted(need_terrain)) if need_terrain else {}
    changes, gains = {}, {}
    for a, b, angle in pairs:
        heights = {}
        if adjust_downtilt and angle is None:
            heights = dict(src_height_m=terrain[a.extra["site_id"]] + a.extra["height_agl_m"],
                           dst_height_m=terrain[b.extra["site_id"]] + b.extra["height_agl_m"])
        orientation = graph.antenna_planner.suggest_directional_orientation(
            a.pos_utm, b.pos_utm, elevation_deg=angle, **heights)
        fields = {"azimuth_deg": orientation["azimuth_deg"]}
        if adjust_downtilt:
            fields["downtilt_deg"] = orientation["downtilt_deg"]
        changes[a.node_id] = fields
        if adjust_downtilt:
            antenna = graph.antenna_catalog[a.extra["antenna_id"]]
            elevation = -fields["downtilt_deg"]
            before = graph._gain_at_geometry(a, b, antenna, elevation)
            horizontal = replace(antenna, azimuth_deg=fields["azimuth_deg"], downtilt_deg=0.0)
            after = graph._gain_at_geometry(a, b, replace(antenna, **fields), elevation)
            gains[a.node_id] = {
                "before_dbi": before,
                "zero_tilt_dbi": graph._gain_at_geometry(a, b, horizontal, elevation),
                "after_dbi": after,
                "delta_db": after - before,
            }
    return {"targets": dict(targets), "changes": changes, "gains": gains}
