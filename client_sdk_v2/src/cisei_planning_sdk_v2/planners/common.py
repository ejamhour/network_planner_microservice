"""Shared HTTP/IO implementations for peer planner interfaces.

PlanningOperations binds a project and handles common candidate requests.
Graph, Cell and Mesh explicitly bind the reusable execution functions below as
their public methods. Planner-specific operations stay in their own classes. This
module contains neither planner algorithms nor another planner inheritance tier.
"""


from contextlib import nullcontext

from ..context import context_for

# Optional presentation hook. Headless SDK calls have no UI dependencies.
_metric_progress = nullcontext


class PlanningOperations:
    kind: str  # Bound by each concrete planner interface; no implicit planner.

    def __init__(self, project):
        self._project = project

    def _request(self, method, path, **kwargs):
        project = self._project
        return project._outputs.request(method, path, worker=True, **kwargs)

    def _failure_groups(self, operation, **options):
        data = self._request("post", f"{self.kind}/solution/{operation}", json=options)
        if not data.get("valid"):
            raise ValueError(data.get("issues"))
        return data["scenarios"]

    def load_failure_scenarios(self, filename="failures.toml"):
        """Read the declared input from the synchronized server workspace."""
        return self._failure_groups("load-failure-scenarios", filename=filename)

    def build_link_failure_scenarios(self, *, simultaneous_failures=1, include_internal=False):
        """Generate named retained-link outages, optionally including internal hops."""
        return self._failure_groups("build-failure-scenarios", scope="links",
                                    simultaneous_failures=simultaneous_failures, include_internal=include_internal)

    def build_interface_failure_scenarios(self, *, simultaneous_failures=1):
        """Generate outages of individual interfaces, including their external access."""
        return self._failure_groups("build-failure-scenarios", scope="interfaces",
                                    simultaneous_failures=simultaneous_failures)

    def build_device_failure_scenarios(self, *, simultaneous_failures=1):
        """Generate simultaneous outages of all interfaces on each selected device."""
        return self._failure_groups("build-failure-scenarios", scope="devices",
                                    simultaneous_failures=simultaneous_failures)

    def build_failure_scenarios(self, *, simultaneous_failures=1, include_internal=False):
        """Return combinations of retained links, including unused alternates."""
        data = self._request("post", f"{self.kind}/solution/build-failure-scenarios", json={
            "simultaneous_failures": simultaneous_failures, "include_internal": include_internal})
        if not data.get("valid"):
            raise ValueError(data.get("issues"))
        return data["scenarios"]

    def simulate_failures(self, *, scenarios, path_metric="max_load_weighted_path",
                          network_metric="default_network", failure_metric="weighted_disconnection"):
        """Evaluate independent failure scenarios remotely and save the latest successful report."""
        from ..artifacts import write_json_artifact
        report = self._request("post", f"{self.kind}/solution/simulate-failures", json={
            "scenarios": [group if isinstance(group, dict) else list(group) for group in scenarios], "path_metric": path_metric,
            "network_metric": network_metric, "failure_metric": failure_metric})
        if report.get("valid"):
            write_json_artifact(self._project.path / "failure_simulations.json", report)
        return report

    def paths_with_failures(self, *, failed_links, path_metric="max_load_weighted_path",
                            network_metric="default_network"):
        """Preview failed interface pairs in either direction without saving or solving."""
        return self._request("post", f"{self.kind}/solution/paths-with-failures", json={
            "failed_links": list(failed_links), "path_metric": path_metric, "network_metric": network_metric})

    def _build_candidate_edges(self, **options):
        return self._request("post", "candidate_edges/build",
                             artifact_operation=True, json={"planner": self.kind, **options})

    def get_candidate_edges(self):
        """Inspect this planner's current candidates; never generate them."""
        return self._request("get", "candidate_edges", params={"planner": self.kind})


def extract_features(self, **options):
    """Fetch candidate geography only. Accepts the same options as prepare_metric_inputs."""
    return _preview_inputs(self, "features/extract", **options)


def prepare_metric_inputs(self, *, placement_level=None, **options):
    """Preview metric inputs through a layer number. Zero selects baseline, None uses all."""
    with _metric_progress(placement_level):
        return _preview_inputs(self, "metrics/prepare", placement_level=placement_level, **options)


def _preview_inputs(self, endpoint, *, placement_level=None, geo_base_url=None, batch_offset=0, batch_size=None,
                    bidirectional=None, assume_symmetric_features=None, geo_user_prefix="planning-api",
                    geo_pool_size=1, geo_timeout=None, feature_cache_name=None, feature_group="full"):
    context = context_for(self._project)
    return self._request("post", f"{self.kind}/{endpoint}", artifact_operation=True, json={
        **({"placement_level": placement_level} if placement_level is not None else {}),
        "geo_base_url": context.features_url if geo_base_url is None else geo_base_url,
        "geo_timeout": context.features_timeout if geo_timeout is None else geo_timeout,
        "feature_cache_name": feature_cache_name, "feature_group": feature_group,
        "batch_offset": batch_offset, "batch_size": batch_size,
        "bidirectional": bidirectional, "assume_symmetric_features": assume_symmetric_features,
        "geo_user_prefix": geo_user_prefix, "geo_pool_size": geo_pool_size})


def compute_metrics(self, *, edge_metrics=None, complete_static_metrics=False, geo_base_url=None, batch_offset=0,
                    batch_size=None, bidirectional=None, assume_symmetric_features=None,
                    geo_user_prefix="planning-api", geo_pool_size=1, geo_timeout=None,
                    feature_cache_name=None, feature_group="full"):
    """Compute one metric batch remotely, or supply explicit candidate costs.

    With batch_size, use the returned batch.next_offset for the next call.
    Feature interpretation and metric evaluation stay on the server. Raw-cache
    updates are automatically saved as output files before return; solving
    is explicit. Recovery retries delivery without computing metrics again.
    """
    context = context_for(self._project)
    geo_base_url = context.features_url if geo_base_url is None else geo_base_url
    geo_timeout = context.features_timeout if geo_timeout is None else geo_timeout
    return self._request("post", f"{self.kind}/metrics/compute", artifact_operation=True, json={
        **({"complete_static_metrics": True} if complete_static_metrics else {}),
        "edge_metrics": edge_metrics, "geo_base_url": geo_base_url,
        "feature_cache_name": feature_cache_name, "feature_group": feature_group,
        "batch_offset": batch_offset, "batch_size": batch_size,
        "bidirectional": bidirectional, "assume_symmetric_features": assume_symmetric_features,
        "geo_user_prefix": geo_user_prefix, "geo_pool_size": geo_pool_size, "geo_timeout": geo_timeout})


def get_metrics(self):
    """Inspect computed costs without fetching raw feature caches."""
    return self._request("get", f"{self.kind}/metrics")


def solve(self, *, max_edge_metric=None, parent_set_size=1):
    """Solve complete metrics and automatically save the full result/checkpoint locally."""
    return self._request("post", f"{self.kind}/solution/solve", artifact_operation=True, json={
        "max_edge_metric": max_edge_metric, "parent_set_size": parent_set_size})


def get_solution(self):
    """Inspect the solution for this worker's current execution."""
    return self._request("get", f"{self.kind}/solution")


def get_result(self, *, parameter_hash=None):
    """Retrieve saved server output without starting or activating a worker."""
    project = self._project
    return project._outputs.request("get", f"{self.kind}/result",
        params={} if parameter_hash is None else {"parameter_hash": parameter_hash})


def save_result(self, path=None, *, parameter_hash=None):
    """Download and atomically save result.json locally; return stage feedback.

    An invalid retrieval report is returned without writing a file. Success
    adds local_path to that report. This never exports the raw feature cache.
    """
    from ..artifacts import write_json_artifact
    report = self.get_result(parameter_hash=parameter_hash)
    if report["valid"]:
        if "artifact" in report:
            saved = self._project._outputs.save_artifact(report["artifact"], path)
        else:
            saved = write_json_artifact(path if path is not None else self._project.path / "result.json", report["result"])
        report = {**report, "local_path": str(saved)}
    return report


def evaluate_paths(self, *, path_metric="max_load_weighted_path", network_metric="default_network"):
    """Evaluate saved preferred paths remotely and persist scores with the result.

    Reuses server scoring routines; never reruns search, Features or solve.
    Attached inventory and its traffic weights come from the project.
    """
    return self._request("post", f"{self.kind}/solution/evaluate-paths", artifact_operation=True,
                         json={"path_metric": path_metric, "network_metric": network_metric})
