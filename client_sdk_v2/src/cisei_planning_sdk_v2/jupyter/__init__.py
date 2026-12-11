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

from .mesh import add_mesh_repeaters, compute_mesh_metrics
__all__ += ["add_mesh_repeaters", "compute_mesh_metrics"]

from .services import show_service_status
__all__ += ["show_service_status"]
