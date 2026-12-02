"""Post-construction neighbor reduction shared by candidate planners."""


def select_degree_edges(edges, nodes, degree, distance):
    """Keep nearest eligible serving neighbors for each unconnected interface.

    Connected sources have no client-capacity quota. Leaf interfaces cannot be
    parents. An undirected router-router edge is retained if either endpoint
    selects it: degree limits parent choices, not total incident edges.
    """
    if degree is None:
        return list(edges)
    if type(degree) is not int or degree < 0:
        raise ValueError("degree must be a nonnegative integer")
    if degree == 0:
        return []
    by_id = {node.node_id: node for node in nodes}
    choices = {}
    retained = set()
    for edge in edges:
        left, right = (by_id[node_id] for node_id in edge)
        if left.connected and right.connected:
            retained.add(frozenset(edge))
        for node, neighbor in ((left, right), (right, left)):
            serves = neighbor.connected or getattr(neighbor, "rpl_relay", neighbor.extra.get("can_route", False))
            if not node.connected and serves:
                choices.setdefault(node.node_id, []).append((distance(node, neighbor), neighbor.node_id, edge))
    for neighbors in choices.values():
        neighbors.sort(key=lambda row: (row[0], row[1]))
        retained.update(frozenset(row[2]) for row in neighbors[:degree])
    return [edge for edge in edges if frozenset(edge) in retained]
