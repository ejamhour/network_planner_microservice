"""Modern project Mesh operations; HTTP orchestration and artifact IO only."""
from math import isfinite
from time import monotonic, sleep

from ..context import context_for
from . import common
from ..errors import OperationWaitTimeout
from ..output_delivery import OutputDeliveryError


class MeshPlanning(common.PlanningOperations):
    kind = "mesh"

    extract_features = common.extract_features
    prepare_metric_inputs = common.prepare_metric_inputs
    compute_metrics = common.compute_metrics
    get_metrics = common.get_metrics
    solve = common.solve
    get_solution = common.get_solution
    evaluate_paths = common.evaluate_paths
    get_result = common.get_result
    save_result = common.save_result

    def optimize_parents(self, *, path_metric, network_metric):
        """Preview parent changes from the saved solve. Each call starts from that same tree.

        The report includes baseline and optimized scores, accepted changes and a
        network snapshot for VisNetworkView. No project artifacts are replaced.
        """
        return self._request("post", "mesh/solution/optimize-parents",
                             json={"path_metric": path_metric, "network_metric": network_metric})

    def search_options(self):
        """Read server-owned search controls, defaults and effective settings."""
        return self._request("get", "mesh/search-options")

    def path_options(self, node_id=None):
        """Inspect eligible sources or parents in the latest accepted network."""
        return self._request("get", "mesh/path-options",
                             params={} if node_id is None else {"node_id": node_id})

    def inspect_link(self, src, dst):
        """Resolve a selected source/parent pair without searching or proposing."""
        return self._request("get", "mesh/link", params={"src": src, "dst": dst})

    def add_repeaters(self, *, preserve_planned_links=None, max_rounds=None, retry_configs=None, wait=True,
                      on_progress=None, poll_interval=1.0, timeout=None,
                      geo_base_url=None, geo_timeout=None, **options):
        """Continue the latest network, optionally bounded by node studies.

        Set preserve_planned_links=True on the first batch to keep the explicit
        input forest and expand only disconnected radios. None inherits the
        project setting or the current batch mode.
        Search/validation/retries run on the server. None means run until
        complete or exhausted. A scheduling acknowledgement is not completion;
        waiting returns only after the final artifacts have been saved locally.
        A client timeout or callback exception does not cancel the server job.
        """
        if preserve_planned_links is not None:
            options["preserve_planned_links"] = preserve_planned_links
        return self._start("expansions", {"max_rounds": max_rounds,
            "retry_configs": retry_configs, "options": options, "geo_base_url": context_for(self._project).features_url if geo_base_url is None else geo_base_url,
            "geo_timeout": context_for(self._project).features_timeout if geo_timeout is None else geo_timeout},
            wait=wait, on_progress=on_progress, poll_interval=poll_interval, timeout=timeout)

    def propose_link(self, node_id, parent_id, *, wait=True, on_progress=None,
                     poll_interval=1.0, timeout=None, geo_base_url=None, geo_timeout=None, **options):
        """Save a separate redesign proposal; leave the accepted network intact."""
        return self._start("proposals", {"node_id": node_id, "parent_id": parent_id,
            "options": options, "geo_base_url": context_for(self._project).features_url if geo_base_url is None else geo_base_url,
            "geo_timeout": context_for(self._project).features_timeout if geo_timeout is None else geo_timeout}, wait=wait,
            on_progress=on_progress, poll_interval=poll_interval, timeout=timeout)

    @staticmethod
    def _check_wait(on_progress, poll_interval, timeout):
        if on_progress is not None and not callable(on_progress):
            raise TypeError("on_progress must be callable")
        if not isfinite(poll_interval) or poll_interval <= 0:
            raise ValueError("poll_interval must be finite and positive")
        if timeout is not None and (not isfinite(timeout) or timeout < 0):
            raise ValueError("timeout must be finite and nonnegative")

    def _start(self, path, body, *, wait, on_progress, poll_interval, timeout):
        self._check_wait(on_progress, poll_interval, timeout)
        report = self._request("post", f"mesh/{path}", artifact_operation=True,
                               background=True, json=body)
        if not wait or report.get("state") != "running":
            return report
        return self.wait_operation(report["operation_id"], on_progress=on_progress,
                                   poll_interval=poll_interval, timeout=timeout)

    def get_operation(self, operation_id):
        """Inspect a running job, or deliver and return its final report.

        Uses storage scope, so reconnecting does not start a worker or a search.
        """
        return self._project.recover_operation(operation_id)

    def wait_operation(self, operation_id, *, on_progress=None, poll_interval=1.0, timeout=None):
        """Poll a saved operation ID; timeout stops waiting, never server work."""
        self._check_wait(on_progress, poll_interval, timeout)
        deadline = None if timeout is None else monotonic() + timeout
        while True:
            report = self.get_operation(operation_id)
            if report.get("state") != "running":
                return report
            if on_progress is not None:
                on_progress({**report.get("report", {}), "operation_id": operation_id, "state": "running"})
            remaining = None if deadline is None else deadline - monotonic()
            if remaining is not None and remaining <= 0:
                raise OperationWaitTimeout(operation_id)
            sleep(poll_interval if remaining is None else min(poll_interval, remaining))

    def get_proposal(self):
        """Inspect the current decision and save its announced artifacts locally."""
        project = self._project
        report = project._outputs.request("get", "mesh/proposal")
        try:
            for artifact in report["artifacts"]:
                project._outputs.save_artifact(artifact)
        except (OSError, ValueError) as exc:
            raise OutputDeliveryError(report.get("publication_operation_id"), report,
                "Proposal artifact delivery failed; recover by operation ID or retry get_proposal") from exc
        return report

    def apply_proposal(self, proposal_id):
        """Apply the saved link and deliver the accepted network; never search again."""
        self._check_proposal_id(proposal_id)
        return self._request("post", f"mesh/proposals/{proposal_id}/apply", artifact_operation=True)

    def discard_proposal(self, proposal_id):
        """Clear the pending decision without requiring an active worker."""
        self._check_proposal_id(proposal_id)
        return self._project._outputs.request("post", f"mesh/proposals/{proposal_id}/discard",
                                              artifact_operation=True)

    @staticmethod
    def _check_proposal_id(proposal_id):
        from uuid import UUID
        if not isinstance(proposal_id, str) or UUID(proposal_id).hex != proposal_id:
            raise ValueError("Invalid proposal ID")

    def build_candidate_edges(self, *, preserve_existing=True):
        """Generate Mesh candidates after the explicit repeater-addition stage."""
        return self._build_candidate_edges(preserve_existing=preserve_existing)

    def remove_unused_repeaters(self):
        """Prune optional repeaters after solve and save the complete final state."""
        return self._request("post", "mesh/remove_unused_repeaters", artifact_operation=True)
