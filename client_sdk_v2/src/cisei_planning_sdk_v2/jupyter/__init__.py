"""Optional active notebook controls; core SDK and HTML UI do not import this."""
from .replanning import LinkReplanningControl, open_saved_project, close_project_control, open_example, open_source_example
from .cell import compute_cell_metrics, CellLinkInspector, show_cell_candidates, show_cell_evaluation, show_cell_metrics, show_cell_solution

__all__ = ['LinkReplanningControl', 'open_saved_project', 'close_project_control', 'open_example',
           'open_source_example', 'compute_cell_metrics', 'CellLinkInspector', 'show_cell_candidates', 'show_cell_evaluation',
           'show_cell_metrics', 'show_cell_solution']

from .cell_panel import CellPlanningPanel
__all__.append("CellPlanningPanel")

from .graph import compute_graph_metrics, show_graph_candidates, show_graph_metrics, show_graph_solution
__all__ += ["compute_graph_metrics", "show_graph_candidates", "show_graph_metrics", "show_graph_solution"]

from .replacements import show_replacement_rules
__all__.append("show_replacement_rules")

# Explicit Jupyter imports prepare feedback even when users start with offline
# authoring and skip the project-opening cells. Core/authoring imports stay clean.
from .feedback import install_notebook_feedback as _install_notebook_feedback
_install_notebook_feedback()
del _install_notebook_feedback
