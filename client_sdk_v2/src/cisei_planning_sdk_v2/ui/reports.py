"""Build local, read-only HTML reports from API responses or saved artifacts."""
from copy import deepcopy
from html import escape
from pathlib import Path

from ..artifacts import write_text_artifact
from .viewers import _read, _viewer_html


_LINK_COLUMNS = {
    "src": "Source interface", "dst": "Destination interface",
    "tech": "Technology", "distance_m": "Distance (m)", "metric": "Link cost",
}


class _ReportView:
    def to_html(self):
        return _viewer_html("_report.html", self._data)

    def save_html(self, path):
        path = Path(path).expanduser()
        if path.suffix.lower() not in {".html", ".htm"}:
            raise ValueError("Save the viewer to a separate .html or .htm file")
        return write_text_artifact(path, self.to_html())

    def _repr_html_(self):
        title = escape(self._data["title"], quote=True)
        return (f'<iframe title="{title}" sandbox="allow-scripts" '
                'style="width:100%;height:620px;border:1px solid #d8e2ec;border-radius:10px" '
                f'srcdoc="{escape(self.to_html(), quote=True)}"></iframe>')


class MetricsView(_ReportView):
    """Browse computed link costs from a metric response or saved result.json."""

    def __init__(self, source):
        report = _read(source)
        rows = report.get("metrics", report.get("metric_edges"))
        if not isinstance(rows, list):
            raise ValueError("Expected computed link metrics")
        self._data = {"title": "Link metrics", "summary": {"Computed links": len(rows)},
                      "sections": [{"title": "Computed links", "columns": _LINK_COLUMNS,
                                    "rows": deepcopy(rows)}]}


class EvaluationView(_ReportView):
    """Browse quality, selected links and Cell assignments from an evaluation."""

    def __init__(self, source):
        report = _read(source)
        quality = report["quality_summary"]
        sections = [
            {"title": "Interface quality", "rows": report["quality"], "columns": {
                "node_id": "Interface", "tech": "Technology", "quality": "Quality",
                "rank": "Route cost", "parent": "Parent interface"}},
            {"title": "Selected links", "rows": report["result_edges"], "columns": _LINK_COLUMNS},
        ]
        if cell := report.get("cell"):
            sections.extend([
                {"title": "Client service", "rows": cell["client_service"], "columns": {
                    "client_node_id": "Client interface", "served": "Served", "cell_node_id": "Cell interface",
                    "selected_metric": "Link cost", "rank": "Route cost"}},
                {"title": "Cell load", "rows": cell["cell_load"], "columns": {
                    "cell_node_id": "Cell interface", "freq_mhz": "Frequency (MHz)",
                    "served_clients": "Served clients"}},
            ])
        self._data = {"title": "Planning evaluation", "summary": {
            "Rank threshold": quality["rank_threshold"], "Targets": quality["total_targets"],
            "Good": quality["good_targets"], "Poor": quality["poor_targets"],
            "Unserved": quality["unserved_targets"]}, "sections": deepcopy(sections)}


class FeatureReportView(_ReportView):
    """Display structured link-inspection output from the Features SDK."""

    def __init__(self, data, *, title):
        self._data = {"title": title, "record": deepcopy(data)}


class PathEvaluationView(_ReportView):
    """Saved load-weighted path scores and network summary; no calculations."""
    def __init__(self, source=None):
        from .project_sources import resolve_source
        source = resolve_source(source, artifact='result.json')
        report = _read(source)
        evaluation = report.get('network_evaluation')
        if not isinstance(evaluation, dict):
            from ..errors import PathEvaluationUnavailable
            raise PathEvaluationUnavailable(
                'No saved path evaluation is available for this solution. '
                'Run the Evaluate paths cell (project.mesh.evaluate_paths() for Mesh), '
                'then display PathEvaluationView() again. The viewer does not calculate scores.'
            )
        summary = evaluation['summary']
        self._data = {'title': 'Path and network evaluation', 'summary': {
            'Path metric': evaluation['path_metric'], 'Network metric': evaluation['network_metric'],
            'Network score': evaluation['network_score'], 'Served paths scored': summary['path_count'],
            'Worst path score': summary['worst_path']['score'],
            **{key.upper(): value for key, value in summary['quantiles'].items()}},
            'sections': [{'title': 'Preferred path scores', 'columns': {'node_id': 'Origin interface', 'score': 'Score'},
                          'rows': [{'node_id': key, 'score': value} for key,value in evaluation['path_scores'].items()]}]}
