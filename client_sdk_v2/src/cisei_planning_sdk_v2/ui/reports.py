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

        if 'path_rows' not in evaluation:
            return  # Older saved results contain only the origin and score.
        links = evaluation['link_rows']
        self._data['title'] = 'Optimized paths and links' if 'optimized' in report else 'Path and link evaluation'
        self._data['summary']['Links on paths'] = len(links)
        self._data['summary']['Peak weighted load'] = links[0]['weighted_load'] if links else 0
        columns = {'node_id': 'Origin interface', 'devices': 'Devices', 'local_load': 'Local load',
                   'bottleneck': 'Bottleneck link', 'load': 'Link load', 'cost': 'Cost',
                   'weighted_load': 'Weighted load'}
        if evaluation['path_metric'] != 'max_load_weighted_path':
            columns['score'] = 'Path score'
        self._data['sections'] = [
            {'title': 'Paths', 'columns': columns, 'rows': evaluation['path_rows'],
             'description': 'One row per scored origin. Select an origin to inspect its route. '
                            'For ties, the first maximum from the origin is shown.'},
            {'title': 'Links', 'columns': {'source': 'Source', 'destination': 'Destination',
                'crossing': 'Paths crossing', 'limited': 'Paths limited', 'load': 'Total load',
                'cost': 'Cost', 'weighted_load': 'Weighted load'}, 'rows': links,
             'description': 'Weighted load = total traffic × link cost. Paths limited counts '
                            'routes where this link reaches the maximum, including ties.'}]
        if 'failed_links' in report:
            self._data['title'] = 'Link failure evaluation'
            counts = report['impact_counts']
            self._data['summary'].update({
                'Failed links': len(report['failed_links']),
                'Rerouted': counts.get('rerouted', 0),
                'Disconnected': counts.get('disconnected', 0),
                'Previously unserved': counts.get('previously unserved', 0)})
            if not evaluation['path_rows']:
                self._data['summary']['Peak weighted load'] = None
            rows = [{**row, 'original_path': ' → '.join(row['original_path']) or None,
                     'surviving_path': ' → '.join(row['surviving_path']) or None}
                    for row in report['impacts']]
            failures = ', '.join(f'{a} ↔ {b}' for a, b in report['failed_links']) or 'None'
            self._data['sections'].insert(0, {
                'title': 'Impact', 'rows': rows,
                'description': f'Failed links: {failures}. Scores cover surviving paths only.',
                'columns': {'device_id': 'Device', 'equipment_id': 'Attached equipment',
                            'status': 'Status', 'original_path': 'Original path',
                            'surviving_path': 'Surviving path'}})


class FailureSimulationView(_ReportView):
    """Browse a v1 server report without reconstructing routes or scoring locally."""

    def __init__(self, source):
        report = _read(source)
        if report.get('version') != 1 or not report.get('valid', True):
            raise ValueError(report.get('issues') or 'Expected a version 1 failure simulation report')
        base = report['baseline']['network']
        summary = {'Scenarios': len(report['simulations']), 'Baseline served': base['served_equipment'],
                   'Baseline traffic': base['served_traffic'], 'Baseline network score': base['network_score'],
                   'Path metric': report['path_metric'], 'Network metric': report['network_metric']}
        columns = {'id': 'Scenario', 'failures': 'Failure', 'disconnected_equipment': 'Disconnected equipment'}
        description = 'Select a scenario to inspect equipment and links.'
        if 'failure_metric' in report:
            summary.update({'Failure metric': report['failure_metric'], 'Failure score': report['failure_score']})
            columns.update({'by_type': 'Disconnected by type', 'rerouted_equipment': 'Rerouted',
                            'lost_traffic_pct': 'Lost traffic (%)', 'score_change_pct': 'Network score change (%)'})
            description += ' Percentages use the served baseline. A dash means no comparison is available.'
        else:
            columns.update({'rerouted_equipment': 'Rerouted', 'lost_traffic': 'Lost traffic',
                            'network_score': 'Network score'})
        self._data = {
            'title': 'Failure simulations',
            'summary': summary,
            'study': report,
            'sections': [
                {'title': 'Simulations', 'description': description, 'columns': columns},
                {'title': 'Equipment', 'description': 'Routes run from origin to root.',
                 'columns': {'equipment_id': 'Equipment', 'equipment_type': 'Type', 'status': 'Status',
                             'traffic_units': 'Traffic', 'before': 'Baseline route', 'after': 'Current route',
                             'path_score': 'Score', 'limits': 'Bottlenecks'}},
                {'title': 'Links', 'description': 'All retained links, including unused alternatives.',
                 'columns': {'link': 'Link', 'status': 'Status', 'equipment_count': 'Equipment',
                             'traffic_units': 'Traffic', 'metric': 'Cost', 'before': 'Baseline load',
                             'weighted_load': 'Weighted load', 'bottleneck_count': 'Limited items'}}]}


class FailureComparisonView(_ReportView):
    """Display two server evaluations of the same ordered contingencies."""

    def __init__(self, before, after):
        left, right = _read(before), _read(after)

        def signature(study):
            links = {e['link_id']: tuple(sorted((e['src'], e['dst']))) for e in study['links']}
            return [(case['normalized_weight'], sorted(links[i] for i in case['failed_links']),
                     case['failed_devices'], case['failed_interfaces']) for case in study['simulations']]

        for key in ('failure_metric', 'path_metric', 'network_metric', 'equipment'):
            if left[key] != right[key]:
                raise ValueError(f'Incompatible reports: {key}')
        if signature(left) != signature(right):
            raise ValueError('Use identical scenarios and weights in the same order')
        if any(left['baseline']['network'][k] != right['baseline']['network'][k]
               for k in ('served_equipment', 'served_traffic')):
            raise ValueError('Baseline service differs between the two studies')
        rows = []
        for a, b in zip(left['simulations'], right['simulations']):
            rows.append(dict(scenario=a['scenario_id'], failure=a['name'],
                             before=a['network']['disconnected_equipment'],
                             after=b['network']['disconnected_equipment'],
                             rerouted=b['network']['rerouted_equipment'],
                             loss_before=a['lost_traffic_pct'], loss_after=b['lost_traffic_pct']))
        self._data = {
            'title': 'Failure comparison',
            'summary': {'Failure metric': left['failure_metric'], 'Scenarios': len(rows),
                        'Failure score before': left['failure_score'], 'Failure score after': right['failure_score']},
            'sections': [{'title': 'Before and after',
                          'description': 'Each row compares the same failure under both designs.',
                          'columns': {'scenario': 'Scenario', 'failure': 'Failure',
                                      'before': 'Disconnected before', 'after': 'Disconnected after',
                                      'rerouted': 'Rerouted after', 'loss_before': 'Lost traffic before (%)',
                                      'loss_after': 'Lost traffic after (%)'},
                          'rows': rows}]}
