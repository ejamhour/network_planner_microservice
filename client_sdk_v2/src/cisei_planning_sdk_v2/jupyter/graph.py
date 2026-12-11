"""Graph notebook displays and batching through ordinary public Graph calls."""
from .cell import _CellCandidatesView, _candidate_views, _compute_metrics_batches
from .cell import show_cell_metrics as show_graph_metrics
from ..ui import VisNetworkView


def compute_graph_metrics(project, *, geo_base_url=None, batch_size=20, batch_offset=0,
                          geo_timeout=None, feature_cache_name=None, feature_group="full", on_batch=None):
    return _compute_metrics_batches(project.graph, geo_base_url=geo_base_url, batch_size=batch_size,
        batch_offset=batch_offset, geo_timeout=geo_timeout, feature_cache_name=feature_cache_name,
        feature_group=feature_group, on_batch=on_batch)


def show_graph_candidates(report, *, technology_labels=None):
    if not report.get('valid'):
        print('Could not build Graph candidates. Check project status and inputs.')
        return
    view = _CellCandidatesView(report, title='Hybrid network candidates',
                               technology_labels=technology_labels)
    if report.get('project_id'):
        _candidate_views[report['project_id']] = view
    return view


def show_graph_solution(project, report, *, edge_threshold=2.0, technology_labels=None):
    if not report.get('valid'):
        print('Could not solve the Graph plan. Complete its link costs first.')
        return
    return VisNetworkView(project.path / 'result.json', title='LTE / Wi-SUN hybrid solution',
                          solution_controls=True, edge_threshold=edge_threshold, technology_labels=technology_labels)
