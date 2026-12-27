"""Optional active notebook controls; core SDK and HTML UI do not import this."""
from .replanning import LinkInspectionAndReplanningControl, LinkReplanningControl, open_saved_project, close_project_control, open_example, open_source_example
from .cell import compute_cell_metrics, CellLinkInspector, show_cell_candidates, show_cell_evaluation, show_cell_metrics, show_cell_solution

__all__ = ['LinkInspectionAndReplanningControl', 'LinkReplanningControl', 'open_saved_project', 'close_project_control', 'open_example',
           'open_source_example', 'compute_cell_metrics', 'CellLinkInspector', 'show_cell_candidates', 'show_cell_evaluation',
           'show_cell_metrics', 'show_cell_solution']

from .panels import BasePlanningPanel, CellPlanningPanel, HybridPlanningPanel, MeshPlanningPanel
__all__ += ["BasePlanningPanel", "CellPlanningPanel", "HybridPlanningPanel", "MeshPlanningPanel"]

from .graph import compute_graph_metrics, show_graph_candidates, show_graph_metrics, show_graph_solution
__all__ += ["compute_graph_metrics", "show_graph_candidates", "show_graph_metrics", "show_graph_solution"]

from .replacements import show_replacement_rules, show_replacement_preview
__all__.extend(["show_replacement_rules", "show_replacement_preview"])

# Explicit Jupyter imports prepare feedback even when users start with offline
# authoring and skip the project-opening cells. Core/authoring imports stay clean.
from .feedback import install_notebook_feedback as _install_notebook_feedback
_install_notebook_feedback()
del _install_notebook_feedback

from ..planners import common as _planner_operations
from .metric_progress import metric_progress as _metric_progress
_planner_operations._metric_progress = _metric_progress

from .mesh import (add_mesh_repeaters, compute_mesh_metrics, show_parent_options,
                   show_parent_optimization, show_parent_network)
__all__ += ["show_parent_options", "show_parent_optimization", "show_parent_network"]
__all__ += ["add_mesh_repeaters", "compute_mesh_metrics"]

from .services import show_service_status
__all__ += ["show_service_status"]


def open_baseline_example(project_name, *, workspace=None, network_url=None, timeout=300):
    """Locate a calibration folder without opening a topology worker."""
    from .replanning import _example_client
    from ..baseline import BaselineProject
    client, folder = _example_client(project_name, workspace, network_url, timeout)
    return BaselineProject(client, folder)


__all__.append("open_baseline_example")

from .panels import AntennaPlanningPanel
__all__ += ["AntennaPlanningPanel"]

from .antenna import show_directional_proposal, show_omni_proposal, show_effective_gains, show_antenna_placements
__all__ += ["show_directional_proposal", "show_omni_proposal", "show_effective_gains", "show_antenna_placements"]
