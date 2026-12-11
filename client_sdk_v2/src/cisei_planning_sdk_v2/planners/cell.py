"""Cell planning calls for a server-managed project."""
from . import common


class CellPlanning(common.PlanningOperations):
    kind = "cell"

    # Reuse implementations without introducing a second base-class tier.
    compute_metrics = common.compute_metrics
    get_metrics = common.get_metrics
    solve = common.solve
    get_solution = common.get_solution
    evaluate_paths = common.evaluate_paths
    get_result = common.get_result
    save_result = common.save_result

    def evaluate(self, *, rank_threshold):
        """Evaluate the current solution and deliver evaluation.json locally."""
        return self._request("post", "cell/evaluation", artifact_operation=True,
                             json={"rank_threshold": rank_threshold})

    def inspect_link(self, src, dst):
        """Resolve the current radio link geometry and heights for feature inspection."""
        return self._request("get", "cell/link", params={"src": src, "dst": dst})

    def reset_sector_orientations(self):
        """Remove applied orientations and recompile the original placements."""
        return self._request("post", "cell/sectors/reset", artifact_operation=True)

    def apply_sector_orientations(self, **settings):
        """Tune eligible sectors, save their placement overrides and recompile."""
        return self.tune_sectors(apply_rotation=True, **settings)

    def remove_sector_orientations(self):
        """Remove the generated placement overrides and recompile."""
        return self.reset_sector_orientations()

    def build_candidate_edges(self, *, preserve_existing=True, primary_tech="lte",
                              sector_aware=True, limit_m=None, degree=None):
        """Generate candidates; degree caps nearest eligible source interfaces per client.

        It is not a per-sector client-capacity limit or a retained-parent count.
        """
        return self._build_candidate_edges(
            preserve_existing=preserve_existing, primary_tech=primary_tech,
            sector_aware=sector_aware, limit_m=limit_m, degree=degree)

    def tune_sectors(self, *, primary_tech="lte", site_ids=None, apply_rotation=True,
                     prune_empty=False, step_deg=5.0, uncovered_weight=10.0,
                     imbalance_weight=1.0, sector_aware=True, limit_m=None, degree=None):
        """Tune only profiles permitting auto_tune; preview with apply_rotation=False.

        Applying creates a placement file and recompiles the scenario. No confirmation,
        local search, file expansion or input-file rewriting occurs in the SDK.
        Effective placement/checkpoint files are saved before the report returns.
        """
        return self._request("post", "cell/sectors/tune", artifact_operation=True, json={
            "primary_tech": primary_tech, "site_ids": site_ids,
            "apply_rotation": apply_rotation, "prune_empty": prune_empty,
            "step_deg": step_deg, "uncovered_weight": uncovered_weight,
            "imbalance_weight": imbalance_weight, "sector_aware": sector_aware,
            "limit_m": limit_m, "degree": degree})
