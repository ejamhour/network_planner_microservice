"""Static Graph planning calls for a server-managed project."""
from . import common


class GraphPlanning(common.PlanningOperations):
    kind = "graph"

    # Reuse implementations without introducing a second base-class tier.
    extract_features = common.extract_features
    prepare_metric_inputs = common.prepare_metric_inputs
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

    def tune_directional_antennas(self, targets=None, *, adjust_downtilt=True,
                                  geo_base_url=None, geo_timeout=None):
        """Request a server placement proposal. Omit targets for directional interfaces with one installed RF neighbor."""
        context = common.context_for(self._project)
        return self._request("post", "graph/tune-directional-antennas", artifact_operation=True,
            json={"targets": targets, "adjust_downtilt": adjust_downtilt,
                  "geo_base_url": context.features_url if geo_base_url is None else geo_base_url,
                  "geo_timeout": context.features_timeout if geo_timeout is None else geo_timeout})

    def apply_directional_antennas(self, proposal_id, *, raise_on_error=False):
        """Commit exactly the angles from a successful directional preview."""
        from ..project import _checked
        report = self._request("post", "graph/directional-antennas/apply", artifact_operation=True,
                             json={"proposal_id": proposal_id})
        return _checked(report, raise_on_error)

    def tune_omni_antennas(self, targets=None, *, weights=None, shadow_width_deg=None, shadow_loss_db=None):
        """Preview pole shadow orientations for patterned omnis and known RF peers."""
        return self._request("post", "graph/tune-omni-antennas", artifact_operation=True,
                             json=dict(targets=targets, weights=weights, shadow_width_deg=shadow_width_deg,
                                       shadow_loss_db=shadow_loss_db))

    def apply_omni_antennas(self, proposal_id, *, raise_on_error=False):
        """Apply exactly the shadow settings of a current preview."""
        from ..project import _checked
        report = self._request("post", "graph/omni-antennas/apply", artifact_operation=True,
                             json={"proposal_id": proposal_id})
        return _checked(report, raise_on_error)

    def installed_diagnosis(self):
        from ..baseline import InstalledDiagnosis
        return InstalledDiagnosis(self._project)
