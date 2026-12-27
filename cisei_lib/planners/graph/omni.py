"""Translate installed or explicit interface pairs into angular shadow proposals."""
from ..shared.antenna_planner import bearing_deg, pole_shadow_loss_db
from .neighbors import installed_rf_neighbors


def omni_proposal(graph, *, targets=None, weights=None, shadow_width_deg=None, shadow_loss_db=None):
    nodes, installed = installed_rf_neighbors(graph)

    def antenna(iid):
        return graph.antenna_catalog[nodes[iid].extra["antenna_id"]]

    if targets is None:
        targets = {iid: sorted(peers) for iid, peers in installed.items()
                   if antenna(iid).kind == "omni" and antenna(iid).model_id}
    if not targets:
        raise ValueError("No patterned omni interfaces with RF neighbors")
    weights = weights or {}
    if weights.keys() - targets.keys():
        raise ValueError("Weights reference an unselected source")
    changes, reports = {}, {}
    for iid, peers in targets.items():
        if iid not in nodes or antenna(iid).kind != "omni" or not antenna(iid).model_id:
            raise ValueError(f"Expected an active omni with a radiation pattern: {iid}")
        if not peers or len(set(peers)) != len(peers):
            raise ValueError(f"Expected distinct RF neighbors for {iid}")
        priority = weights.get(iid, {})
        if priority.keys() - set(peers):
            raise ValueError(f"Unknown weighted neighbor for {iid}")
        src, spec = nodes[iid], antenna(iid)
        bearings = []
        for peer in peers:
            dst = nodes.get(peer)
            if dst is None or not graph._compatible(src, dst):
                raise ValueError(f"Incompatible RF neighbor: {iid} -> {peer}")
            if src.pos_utm is None or dst.pos_utm is None or tuple(src.pos_utm) == tuple(dst.pos_utm):
                raise ValueError(f"Undefined bearing: {iid} -> {peer}")
            bearings.append(bearing_deg(src.pos_utm, dst.pos_utm))
        current = {k: v for k, v in {
            "shadow_azimuth_deg": spec.effective_shadow_azimuth_deg,
            "shadow_width_deg": spec.shadow_width_deg,
            "shadow_loss_db": spec.shadow_loss_db,
        }.items() if v is not None}
        width = shadow_width_deg if shadow_width_deg is not None else current.get("shadow_width_deg", 60)
        loss = shadow_loss_db if shadow_loss_db is not None else current.get("shadow_loss_db", 8)
        result = graph.antenna_planner.suggest_omni_shadow(
            bearings, shadow_width_deg=width, shadow_loss_db=loss,
            weights=[priority.get(peer, 1) for peer in peers])
        changes[iid] = {k: result[k] for k in ("shadow_azimuth_deg", "shadow_width_deg", "shadow_loss_db")}
        changes[iid]["shadow_opposite"] = False
        links = {}
        for peer, bearing, after in zip(peers, bearings, result["losses_db"]):
            before = pole_shadow_loss_db(bearing_deg=bearing, modifier=current)
            links[peer] = dict(bearing_deg=bearing, weight=priority.get(peer, 1),
                               before_db=before, after_db=after, gain_delta_db=before - after)
        reports[iid] = dict(current=current, neighbors=links,
                            minimum_clearance_deg=result["minimum_clearance_deg"],
                            shadowed_before=[p for p in peers if links[p]["before_db"] > 0],
                            shadowed_after=[p for p in peers if links[p]["after_db"] > 0])
    return dict(targets=targets, changes=changes, shadows=reports)
