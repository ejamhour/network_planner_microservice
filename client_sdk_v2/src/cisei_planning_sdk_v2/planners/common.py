"""Shared HTTP/IO implementations for peer planner interfaces.

PlanningOperations binds a project and handles common candidate requests.
Graph, Cell and Mesh explicitly bind the reusable execution functions below as
their public methods. Planner-specific operations stay in their own classes. This
module contains neither planner algorithms nor another planner inheritance tier.
"""


from ..context import context_for


class PlanningOperations:
    kind: str  # Bound by each concrete planner interface; no implicit planner.

    def __init__(self, project):
        self._project = project

    def _request(self, method, path, **kwargs):
        project = self._project
        return project._outputs.request(method, path, worker=True, **kwargs)

    def _build_candidate_edges(self, **options):
        return self._request("post", "candidate_edges/build",
                             artifact_operation=True, json={"planner": self.kind, **options})

    def get_candidate_edges(self):
        """Inspect this planner's current candidates; never generate them."""
        return self._request("get", "candidate_edges", params={"planner": self.kind})


def compute_metrics(self, *, edge_metrics=None, geo_base_url=None, batch_offset=0,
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
