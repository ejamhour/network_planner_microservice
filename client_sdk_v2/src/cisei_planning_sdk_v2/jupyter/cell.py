"""Notebook displays for Cell planning reports and live Features inspection."""
import os

import ipywidgets as widgets
from IPython.display import display

from .feedback import debug_traceback, error_message
from ..ui import EvaluationView, FeatureReportView, MetricsView, VisNetworkView


def show_cell_candidates(report, *, tuning=None):
    """Draw the radio links considered during candidate generation."""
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
    return VisNetworkView.from_candidates(report, title='LTE candidate connections')


def show_cell_metrics(report):
    """Display the costs returned by the Cell metric operation."""
    if not report['valid'] or not report['complete']:
        print('Link costs are incomplete. Check the Features service and compute the metrics before solving.')
        return
    return MetricsView(report)


def show_cell_solution(project, report):
    """Display the result delivered by a successful solve."""
    if not report['valid']:
        print('Could not solve the Cell plan. Finish calculating the candidate link costs first.')
        return
    return VisNetworkView(project.path / 'result.json', title='LTE selected connections')


def show_cell_evaluation(project, report):
    """Display the evaluation artifact already delivered by the SDK."""
    if not report['valid']:
        print('Could not evaluate the network. Solve the current Cell plan first.')
        return
    return EvaluationView(project.path / report['file'])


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

    def __init__(self, project, candidates, solution=None, *, features_url=None):
        self.project = project
        self.features_url = features_url or os.environ.get('FEATURES_SERVICE_URL', 'http://features:8080')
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
            report = self.project.cell.inspect_link(*self.link.value)
            if not report['valid']:
                self.status.value = 'This link is unavailable. Reopen the inspection panel from the current plan.'
                return
            if self.geo is None:
                from cisei_features_sdk.notebook import FeaturesNotebook
                self.geo = FeaturesNotebook(self.features_url)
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
        except ImportError:
            self.status.value = 'Features notebook tools are unavailable. Check the environment prepared by the terminal script.'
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
