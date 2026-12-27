"""Installed RF neighbors shared by antenna placement workflows."""


def installed_rf_neighbors(graph):
    nodes = {n.node_id: n for n in graph.rpl_nodes if n.extra.get("medium", "rf") == "rf"}
    peers = {}
    for (a, b), attrs in graph.scenario.candidate_edge_attrs.items():
        if attrs.get("origin") != "installed_network" or attrs.get("kind") != "rf":
            continue
        if a == b or a not in nodes or b not in nodes:
            continue
        peers.setdefault(a, set()).add(b)
        peers.setdefault(b, set()).add(a)
    return nodes, peers
