"""Static Graph planning calls for a server-managed project."""
from . import common


class GraphPlanning(common.PlanningOperations):
    kind = "graph"

    # Reuse implementations without introducing a second base-class tier.
    compute_metrics = common.compute_metrics
    get_metrics = common.get_metrics
    solve = common.solve
    get_solution = common.get_solution
    evaluate_paths = common.evaluate_paths
    get_result = common.get_result
    save_result = common.save_result

    def build_candidate_edges(self, *, preserve_existing=True):
        """Generate static candidates from scenario connectivity rules remotely."""
        return self._build_candidate_edges(preserve_existing=preserve_existing)

    def load_edge_metrics(self, filename="edge_metrics.json", *, source=None, complete_static_metrics=False):
        """Submit a frozen list of src/dst/metric records for server validation."""
        import json
        from ..output_delivery import _destination
        folder = self._project.path if source is None else source.path
        records = json.loads(_destination(folder, filename).read_bytes())
        if not isinstance(records, list):
            raise ValueError("Expected a JSON array of edge metrics")
        report = self.compute_metrics(edge_metrics=records, complete_static_metrics=complete_static_metrics)
        if not report.get("complete"):
            raise ValueError(report.get("issues") or "Incomplete edge metrics")
        return report

    def installed_diagnosis(self):
        from ..baseline import InstalledDiagnosis
        return InstalledDiagnosis(self._project)
