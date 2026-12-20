"""Local, read-only preview of the installed preferred-parent tree."""
from collections import defaultdict
import hashlib
import json


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


class PreferredTree:
    def __init__(self, project, result, diagnosis):
        self.nodes = nodes = {n["node_id"]: n for n in result["planned_nodes"]}
        self.edges = edges = {}
        self.children = defaultdict(list)
        incoming = set()
        self.suggestions = []
        self.categories = {}
        for edge in result["candidate_edges"]:
            key, src, dst = edge["link_id"], edge["src"], edge["dst"]
            if (not key or key in edges or dst in incoming or src not in nodes
                    or nodes[dst]["parent"] != src or edge["kind"] not in ("rf", "internal")):
                raise ValueError("Review requires installed links matching the preferred-parent tree")
            incoming.add(dst)
            edges[key] = edge
            self.children[src].append((key, dst))
            self.categories[key] = diagnosis["links"][key]["category"]
            if edge["kind"] == "rf" and self.categories[key] == "review_design":
                self.suggestions.append(key)
        self.roots = {i for i, n in nodes.items() if n["parent"] is None and n["connected"]}
        if self._walk(self.roots, set()) != set(nodes):
            raise ValueError("Incomplete or cyclic installed tree")
        equipment = result["attached_equipment"]
        self.protected = {e["device_id"] for e in equipment}
        self.devices = defaultdict(set)
        for iid, row in nodes.items():
            self.devices[row["device_id"]].add(iid)
        self.source = dict(project=project, scenario_sha256=result["project_run"]["inputs"]["input_hash"],
                           topology_sha256=_digest([edges, nodes]), equipment_sha256=_digest(equipment))

    def _walk(self, starts, excluded):
        pending, seen = list(starts), set()
        while pending:
            iid = pending.pop()
            if iid not in seen:
                seen.add(iid)
                pending.extend(dst for key, dst in self.children[iid] if key not in excluded)
        return seen

    def preview(self, selected, repeaters):
        subtree = self._walk((self.edges[k]["dst"] for k, mode in selected.items()
                              if mode == "subtree"), set())
        removed = set(selected)
        for iid in subtree:
            removed.update(key for key, _ in self.children[iid])
        retained = self.edges.keys() - removed
        connected = self._walk(self.roots, removed)
        occupied = {self.edges[k][end] for k in retained for end in ("src", "dst")}
        eligible = {d for d, ids in self.devices.items() if d not in self.protected
                    and ids <= subtree and ids.isdisjoint(connected) and ids.isdisjoint(occupied)}
        deleted = eligible.intersection(repeaters)
        interfaces = {i for d in deleted for i in self.devices[d]}
        impact = dict(removed_links=sorted(removed), preserved_links=sorted(retained),
                      subtree_interfaces=sorted(subtree), removed_devices=sorted(deleted),
                      removed_interfaces=sorted(interfaces), connected_interfaces=sorted(connected),
                      floating_interfaces=sorted(self.nodes.keys() - connected - interfaces),
                      eligible_repeater_devices=sorted(eligible),
                      protected_devices=sorted(self.protected & {self.nodes[i]["device_id"] for i in subtree}))
        return dict(source=self.source, suggestions=self.suggestions, impact=impact)
