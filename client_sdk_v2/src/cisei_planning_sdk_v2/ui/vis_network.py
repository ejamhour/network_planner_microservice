"""CDN-backed vis-network presentation, without PyVis/NetworkX/IPython imports."""
from math import isfinite
from .viewers import NetworkView


class VisNetworkView(NetworkView):
    """Second renderer for the same saved network artifacts.

    Topology mode spreads interfaces for readability; geographic mode uses saved
    x/y positions. All layout changes affect presentation only. The browser loads
    a pinned, integrity-checked vis-network bundle from cdnjs. Python generates
    HTML without contacting the CDN or any planning service. NetworkView remains
    the independent offline SVG fallback.
    """
    _template_name = "_vis_network.html"

    @classmethod
    def from_configuration(cls, source=None, **kwargs):
        """Display resolved input equipment only, without candidates or planning.

        Reads compiled canonical records; does not expand CSV or compile inputs.
        Optional pole inventories are deliberately not installed network nodes.
        """
        from ..authoring import read_existing_network
        from .viewers import _read
        from .project_sources import resolve_source
        source = resolve_source(source, artifact='compiled_scenario.json')
        network = read_existing_network({'scenario': _read(source), 'result': None})
        rows = []
        for site in network.scenario['sites']:
            devices = {d['device_id']: d for d in site['devices']}
            for interface in site['interfaces']:
                device = devices[interface['device_id']]
                connected = bool(device.get('connected', False))
                relay = bool(interface.get('can_relay', False))
                rows.append({**interface, 'node_id': interface['interface_id'],
                    'site_id': site['site_id'], 'connected': connected, 'rpl_relay': relay,
                    'role': 'Root / POP' if connected else 'Router' if relay else 'Leaf',
                    'x': site.get('x'), 'y': site.get('y')})
        view = cls({'rpl_nodes': rows, 'planned_nodes': [], 'planned_edges': []}, **kwargs)
        view._payload['network']['phase'] = 'input configuration'
        return view

    @classmethod
    def from_candidates(cls, report, *, network=None, project=None, metrics=None, **kwargs):
        """Render candidates; optionally read geometry from a saved network.

        Mesh edge reports omit inventory. Omitted network geometry uses the
        default project, or pass project/network explicitly. No compilation
        or API request is made by the viewer.
        """
        if network is None and (project is not None or 'rpl_nodes' not in report):
            from .project_sources import project_artifact
            from ..context import get_current_project
            try:
                selected_project = get_current_project() if project is None else project
            except ValueError:
                selected_project = None
            if selected_project is not None:
                network = project_artifact(selected_project)
        if network is None:
            view = cls({**report, "planned_nodes": [], "planned_edges": report["candidate_edges"]}, **kwargs)
        else:
            view = cls(network, **kwargs)
            from copy import deepcopy
            view._payload["network"].update({
                "edges": deepcopy(report["candidate_edges"]),
                "candidates": deepcopy(report["candidate_edges"]),
                "planned": [], "metrics": deepcopy(report.get("metrics", [])),
                "counts": deepcopy(report.get("counts", {})),
            })
        if metrics is not None:
            from copy import deepcopy
            view._payload["network"]["metrics"] = deepcopy(metrics.get("metrics", []))
        view._payload["network"]["phase"] = "candidates"
        view._payload["rank_layout_available"] = False
        if kwargs.get("layout") == "rank":
            raise ValueError("Rank layout requires a saved solved network")
        return view

    def __init__(self, source=None, *, title="Saved network — vis-network", layout="topology", attached_equipment=None,
                 solution_controls=False, edge_threshold=2.0, technology_labels=None, focus_pair=None):
        if layout not in {"topology", "geographic", "rank"}:
            raise ValueError("layout must be 'topology', 'geographic' or 'rank'")
        super().__init__(source, title=title, attached_equipment=attached_equipment)
        self._payload['focus_pair'] = None
        if focus_pair is not None:
            if isinstance(focus_pair, str) or len(focus_pair) != 2:
                raise ValueError('focus_pair must contain two interface IDs')
            src, dst = map(str, focus_pair)
            known = {str(row['node_id']) for row in self._payload['network']['nodes']}
            if src == dst or src not in known or dst not in known:
                raise ValueError('focus_pair must identify two different saved interfaces')
            self._payload['focus_pair'] = [src, dst]
            edges = self._payload['network']['edges']
            if not any({str(e['src']), str(e['dst'])} == {src, dst} for e in edges):
                edges.append({'src': src, 'dst': dst, 'selection_preview': True,
                              'description': 'Selection preview only; not an accepted or proposed route'})
        labels = {} if technology_labels is None else dict(technology_labels)
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in labels.items()):
            raise ValueError("technology_labels must map technology keys to display names")
        self._payload["technology_labels"] = labels
        self._payload["rank_layout_available"] = any(
            isinstance(n.get("rank"), (int, float)) and not isinstance(n.get("rank"), bool)
            and isfinite(n["rank"]) and n["rank"] >= 0
            for n in self._payload["network"]["planned"])
        if layout == "rank" and not self._payload["rank_layout_available"]:
            raise ValueError("Rank layout requires a saved solved network")
        self._payload["layout"] = layout
        if isinstance(edge_threshold, bool) or not isinstance(edge_threshold, (int, float)) or not isfinite(edge_threshold) or edge_threshold < 0:
            raise ValueError("edge_threshold must be finite and nonnegative")
        self._payload["solution_controls"] = {"enabled": bool(solution_controls), "edge_threshold": edge_threshold}
