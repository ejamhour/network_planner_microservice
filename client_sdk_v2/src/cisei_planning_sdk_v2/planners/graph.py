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
