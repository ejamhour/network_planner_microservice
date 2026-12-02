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
    def from_candidates(cls, report, **kwargs):
        """Render candidate geometry before metrics or solution are available."""
        view = cls({**report, "planned_nodes": [], "planned_edges": report["candidate_edges"]}, **kwargs)
        view._payload["network"]["phase"] = "candidates"
        return view

    def __init__(self, source, *, title="Saved network — vis-network", layout="topology", attached_equipment=None,
                 solution_controls=False, edge_threshold=2.0):
        if layout not in {"topology", "geographic"}:
            raise ValueError("layout must be 'topology' or 'geographic'")
        super().__init__(source, title=title, attached_equipment=attached_equipment)
        self._payload["layout"] = layout
        if isinstance(edge_threshold, bool) or not isinstance(edge_threshold, (int, float)) or not isfinite(edge_threshold) or edge_threshold < 0:
            raise ValueError("edge_threshold must be finite and nonnegative")
        self._payload["solution_controls"] = {"enabled": bool(solution_controls), "edge_threshold": edge_threshold}
