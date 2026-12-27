"""Structured conditions for caller/UI decisions, without interactive prompts."""
import requests


class StaleAntennaProposal(ValueError):
    """The server rejected an antenna preview after the project changed."""


class PathEvaluationUnavailable(ValueError):
    """A read-only path report requires a saved evaluation first."""


class SavedArtifactsUnavailable(ValueError):
    """Saved generated outputs are missing or no longer match their inventory."""


class OperationWaitTimeout(TimeoutError):
    """The client stopped waiting; server execution is not cancelled."""
    def __init__(self, operation_id):
        self.operation_id = operation_id
        super().__init__(f"Stopped waiting for operation {operation_id}; resume polling by this ID")


class ActiveProjectExists(requests.HTTPError):
    """Close the named active project explicitly before opening another."""
    def __init__(self, detail, *, response=None):
        self.detail = detail
        self.active_project_id = detail.get("active_project_id")
        super().__init__(detail["message"], response=response)
