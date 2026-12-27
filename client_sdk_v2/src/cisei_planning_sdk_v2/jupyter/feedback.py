"""Present actionable notebook errors without exposing exception internals."""
import os
import traceback

from IPython import get_ipython
import requests

from ..errors import StaleAntennaProposal, ActiveProjectExists, OperationWaitTimeout, PathEvaluationUnavailable
from ..output_delivery import OutputDeliveryError
from ..project import ProjectChoiceRequired, ProjectMetadataSaveError


def debug_enabled():
    return os.environ.get('CISEI_NOTEBOOK_DEBUG') == '1'


def error_message(error, fallback, *, recovery='recover the operation before retrying'):
    if isinstance(error, (PathEvaluationUnavailable, StaleAntennaProposal)):
        return str(error)
    if isinstance(error, ActiveProjectExists):
        return 'Close the other active project before opening this one.'
    if isinstance(error, ProjectChoiceRequired):
        return 'Choose whether to resume the saved project or open a new one.'
    if isinstance(error, ProjectMetadataSaveError):
        return 'The project opened, but its recovery information could not be saved. Check workspace write access.'
    if isinstance(error, OutputDeliveryError):
        if error.conflicting_path is not None:
            return (f'The existing file {error.conflicting_path} blocked the download. '
                    f'Move it to a backup name, then {recovery}. '
                    f'Operation ID {error.operation_id}.')
        return f'The output could not be saved locally. Check workspace write access, then {recovery}.'
    if isinstance(error, (OperationWaitTimeout, requests.Timeout)):
        return 'The request timed out. Check the project status before retrying.'
    if isinstance(error, requests.ConnectionError):
        return 'Could not reach the planning service. Check that it is running and reachable.'
    if isinstance(error, FileExistsError):
        return str(error)
    if isinstance(error, FileNotFoundError):
        return fallback + ' Check that the workspace and its saved project files are available.'
    if isinstance(error, PermissionError):
        return 'Check that the notebook kernel has access to the project files.'
    return fallback


def install_notebook_feedback():
    """Present uncaught SDK errors in the guided notebook's IPython session."""
    shell = get_ipython()
    if shell is None or getattr(shell, '_cisei_notebook_feedback', False):
        return
    previous_types = shell.custom_exceptions
    previous_handler = shell.CustomTB

    def show_error(shell, error_type, error, tb, tb_offset=None):
        frames = traceback.walk_tb(tb)
        sdk_failure = any(
            frame.f_globals.get('__name__', '').startswith('cisei_planning_sdk_v2.')
            for frame, _ in frames
        )
        if sdk_failure and not debug_enabled():
            print(error_message(error, 'The planning action could not complete. Check the project status and try again.'))
            return []
        if isinstance(error, previous_types):
            return previous_handler(error_type, error, tb, tb_offset=tb_offset)
        shell.showtraceback((error_type, error, tb), tb_offset=tb_offset)
        return []

    shell.set_custom_exc((Exception,), show_error)
    shell._cisei_notebook_feedback = True


def debug_traceback(enabled):
    if enabled or debug_enabled():
        traceback.print_exc()
