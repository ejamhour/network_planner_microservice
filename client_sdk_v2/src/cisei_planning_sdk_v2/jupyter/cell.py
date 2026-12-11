"""Notebook displays for Cell planning reports and live Features inspection."""
import os
from copy import deepcopy
from hashlib import sha256
import json
from uuid import uuid4

import ipywidgets as widgets
from IPython.display import display, update_display

from .feedback import debug_traceback, error_message
from ..ui import EvaluationView, FeatureReportView, MetricsView, VisNetworkView


# One current view per project. Metrics attach only to its geometry/placement snapshot.
_candidate_views = {}


class _CellCandidatesView(VisNetworkView):
    def __init__(self, report, title="LTE candidate connections", technology_labels=None):
        view = VisNetworkView.from_candidates(report, title=title, technology_labels=technology_labels)
        self._payload = view._payload
        self._display_id = 'cell-candidates-' + uuid4().hex
        self._displayed = False
        self._input_identity = tuple(report.get(key) for key in ('input_revision', 'input_hash'))
        identity = {key: report.get(key) for key in (
            'project_id', 'input_revision', 'input_hash', 'rpl_nodes',
            'candidate_edges', 'antenna_placements')}
        self._snapshot = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()

    def _ipython_display_(self):
        display({'text/html': self._repr_html_()}, raw=True, display_id=self._display_id)
        self._displayed = True

    def set_metrics(self, report):
        self._payload['network']['metrics'] = deepcopy(report.get('metrics', []))
        if self._displayed:
            update_display({'text/html': self._repr_html_()}, raw=True, display_id=self._display_id)


def show_cell_candidates(report, *, tuning=None):
    """Display candidates with collapsed per-link costs populated by show_cell_metrics."""
    if tuning is not None and not tuning['valid']:
        print('Could not apply sector tuning. Check the project status before computing link costs.')
        return
    if not report['valid']:
        print('Could not build Cell candidates. Check the project status and review the inputs.')
        return
    if tuning is not None:
        sites = [row['cell_site_id'] for row in tuning['rotation'] if row['applied']]
        if sites:
            print(f"Applied sector rotations at {', '.join(sites)}. Placements and compilation saved.")
        else:
            print('Tuning kept the current sector orientations.')
        print(f"Candidate links after tuning: {len(report['candidate_edges'])}.")
    view = _CellCandidatesView(report)
    project_id = report.get('project_id')
    previous = _candidate_views.get(project_id) if project_id else None
    if previous is not None and previous._snapshot == view._snapshot:
        view._payload['network']['metrics'] = deepcopy(previous._payload['network'].get('metrics', []))
    if project_id:
        _candidate_views[project_id] = view
    return view


def show_cell_metrics(report):
    """Update the project's displayed candidate graph; never fetch or compute costs."""
    if not report.get('valid'):
        issues = report.get('issues', [])
        print('Link costs could not be updated: ' + '; '.join(
            issue.get('message', issue.get('code', 'Unknown error')) for issue in issues))
        return
    view = _candidate_views.get(report.get('project_id'))
    if view is None:
        print('Display this project’s candidate graph first, then show the saved metrics again. No recomputation is needed.')
        return
    if tuple(report.get(key) for key in ('input_revision', 'input_hash')) != view._input_identity:
        print('These metrics belong to different project inputs. Retrieve current metrics before updating the graph.')
        return
    view.set_metrics(report)
    count = len(report.get('metrics', []))
    status = 'complete' if report.get('complete') else 'partial'
    print(f'Candidate graph updated: {count} computed link costs ({status}). Click a link and expand Metrics.')
    if not view._displayed:
        return view


def compute_cell_metrics(project, *, geo_base_url=None, batch_size=20,
                         batch_offset=0, geo_timeout=None, feature_cache_name=None,
                         feature_group="full", on_batch=None):
    """Run metric batches through the public SDK, saving every batch before continuing.

    No local RF computation or automatic retry. Stop at the first invalid report;
    delivery/HTTP errors propagate so pending operations can be recovered first.
    """
    return _compute_metrics_batches(project.cell, geo_base_url=geo_base_url, batch_size=batch_size,
        batch_offset=batch_offset, geo_timeout=geo_timeout, feature_cache_name=feature_cache_name,
        feature_group=feature_group, on_batch=on_batch)


def _compute_metrics_batches(operations, *, geo_base_url=None, batch_size=20,
                             batch_offset=0, geo_timeout=None, feature_cache_name=None,
                             feature_group="full", on_batch=None):
    if type(batch_size) is not int or batch_size <= 0:
        raise ValueError('batch_size must be a positive integer.')
    if type(batch_offset) is not int or batch_offset < 0:
        raise ValueError('batch_offset must be a nonnegative integer.')
    offset = batch_offset
    while True:
        report = operations.compute_metrics(geo_base_url=geo_base_url,
            geo_timeout=geo_timeout, batch_size=batch_size, batch_offset=offset,
            **({"feature_group": feature_group} if feature_group != "full" else {}),
            **({"feature_cache_name": feature_cache_name} if feature_cache_name is not None else {}))
        if not report.get('valid'):
            print('Metric computation stopped. Review the returned issues before continuing.')
            return report
        batch = report.get('batch', {})
        if on_batch is not None:
            on_batch(report)
        else:
            reuse = report.get('metric_reuse')
            if reuse is not None:
                print(f"Link costs: {batch.get('next_offset', '?')}/{batch.get('total_links', '?')} · "
                      f"reused from construction: {reuse['reused_construction']} · evaluated: {reuse['evaluated']} (this batch)", flush=True)
            else:
                print(f"Saved features: {batch.get('next_offset', '?')}/{batch.get('total_links', '?')} links processed", flush=True)
        if report.get('complete'):
            return report
        next_offset = batch.get('next_offset')
        if type(next_offset) is not int or next_offset <= offset:
            raise ValueError('Metric batch did not advance. Check saved metrics and project status before retrying.')
        offset = next_offset


def show_cell_solution(project, report, *, edge_threshold=2.0):
    """Inspect saved parents and link quality locally, without solving or evaluation calls."""
    if not report['valid']:
        print('Could not solve the Cell plan. Finish calculating the candidate link costs first.')
        return
    return VisNetworkView(project.path / 'result.json', title='LTE selected connections',
                          solution_controls=True, edge_threshold=edge_threshold)


def show_cell_evaluation(project, report):
    """Display the evaluation artifact already delivered by the SDK."""
    if not report['valid']:
        print('Could not evaluate the network. Solve the current Cell plan first.')
        return
    return EvaluationView(project.path / report['file'])


from ..context import context_for


class CellLinkInspector:
    """Browse candidate or selected links. Only Inspect contacts Features."""

    views = {
        'Link profile': 'link_profile',
        'Terrain and surface profiles': 'dem_profiles',
        'Land cover along the link': 'lulc_fresnel',
        'Link features': 'link_features',
    }
    maps = {'Land cover map': 'COVER', 'Terrain map': 'DTM', 'Surface map': 'DSM'}
    buildings = {'Building footprints': 'bldg_fresnel', 'Building heights': 'bldg_profile'}

    def __init__(self, project, candidates, solution=None, *, features_url=None, features_timeout=None, link_resolver=None):
        self.project = project
        self.link_resolver = link_resolver or project.cell.inspect_link
        self.features_url = context_for(project).features_url if features_url is None else features_url
        self.features_timeout = context_for(project).features_timeout if features_timeout is None else features_timeout
        self.geo = None
        edges = candidates.get('candidate_edges', [])
        internal = {frozenset((e['src'], e['dst'])) for e in edges if e.get('kind') == 'internal'}
        self.edges = {'Candidates': [e for e in edges if e.get('kind') != 'internal']}
        if solution is not None:
            self.edges['Selected'] = [
                e for e in solution.get('planned_edges', [])
                if frozenset((e['src'], e['dst'])) not in internal]
        self.group = widgets.Dropdown(description='Links', options=tuple(self.edges))
        self.search = widgets.Text(description='Endpoint', placeholder='Filter by site or interface ID')
        self.link = widgets.Dropdown(description='Link', layout=widgets.Layout(width='95%'))
        self.view = widgets.Dropdown(description='Show', options=tuple(self.views | self.maps | self.buildings))
        self.inspect = widgets.Button(description='Inspect')
        close = widgets.Button(description='Release Features')
        self.release = close
        self.status = widgets.Label()
        self.output = widgets.Output()
        self.group.observe(self._filter, names='value')
        self.search.observe(self._filter, names='value')
        self.inspect.on_click(self._inspect)
        close.on_click(self._close)
        self.widget = widgets.VBox([widgets.HBox([self.group, self.search]), self.link,
                                    widgets.HBox([self.view, self.inspect, close]), self.status, self.output])
        self._filter()

    def _ipython_display_(self):
        display(self.widget)

    def _filter(self, change=None):
        query = self.search.value.strip().casefold()
        self.link.options = [
            (f"{e['src']} → {e['dst']}", (e['src'], e['dst']))
            for e in self.edges[self.group.value]
            if query in e['src'].casefold() or query in e['dst'].casefold()]
        self.inspect.disabled = not self.link.options
        self.status.value = (f'{len(self.link.options)} radio links. Select a link and click Inspect.'
                             if self.link.options else 'No radio links at this stage. Build candidates or solve the plan, then reopen this panel.')
        self.output.clear_output()

    def _inspect(self, _):
        if self.link.value is None:
            return
        self.inspect.disabled = True
        self.status.value = 'Loading the selected link…'
        self.output.clear_output()
        try:
            report = self.link_resolver(*self.link.value)
            if not report['valid']:
                self.status.value = 'This link is unavailable. Reopen the inspection panel from the current plan.'
                return
            if self.geo is None:
                from cisei_features_sdk.notebook import FeaturesNotebook
                self.geo = FeaturesNotebook(self.features_url, timeout=self.features_timeout)
            geo = getattr(self.geo, 'client', self.geo)
            link = report['link']
            geo.link(tuple(link['tx']), tuple(link['rx']), tx_ha=link['tx_ha'],
                     rx_ha=link['rx_ha'], freq_mhz=link['freq_mhz'])
            view = self.view.value
            if view in self.maps:
                result = geo.link_area(self.maps[view])
            elif view in self.buildings:
                geo.bldg_prepare()
                result = getattr(geo, self.buildings[view])()
            else:
                result = getattr(geo, self.views[view])()
            payload = getattr(result, 'payload', result)
            with self.output:
                display(FeatureReportView(payload, title=view) if isinstance(payload, (dict, list)) else payload)
            self.status.value = 'Showing the selected link.'
        except ImportError as exc:
            missing = exc.name or 'unknown import'
            self.status.value = (f'Features inspection dependency is unavailable: {missing}. '
                                 'Run .devcontainer/install-notebook-tools.sh in the container terminal, then recreate this panel.')
            debug_traceback(False)
        except Exception as exc:
            self.status.value = error_message(exc, 'Could not inspect the link. Check the Features service and try again.')
            debug_traceback(False)
        finally:
            self.inspect.disabled = not self.link.options

    def _close(self, _):
        if self.geo is not None:
            try:
                self.geo.close_worker()
            except Exception:
                self.status.value = 'Could not release the Features session. Try again.'
                debug_traceback(False)
                return
            self.geo = None
        self.status.value = 'Features session released.'
