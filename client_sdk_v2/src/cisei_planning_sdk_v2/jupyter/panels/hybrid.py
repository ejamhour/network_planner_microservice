"""Two-project replacement/Graph workflow controls; no radio-specific algorithms."""
import asyncio
from html import escape
from pathlib import Path

import ipywidgets as widgets
from IPython.display import display

from ...authoring import preview_replacements, prepare_derived_project, ReplacementSetError
from ...ui import VisNetworkView
from ..graph import compute_graph_metrics
from ..replacements import show_replacement_preview
from ..replanning import open_source_example
from ..feedback import error_message


from ...context import get_context
from .base import BasePlanningPanel


class HybridPlanningPanel(BasePlanningPanel):
    """Explicit local replacement and remote Graph actions over existing projects.

    Construction and tab navigation perform no IO. Settings describe the next
    operation. Preparing a changed study requires the explicit backup checkbox.
    """
    actions = ('preview', 'prepare', 'open', 'saved', 'candidates', 'metrics', 'solve', 'close')
    titles = ('Replacement preview', 'Prepare phase 2', 'Open phase 2', 'Load saved views',
              'Build candidates', 'Compute metrics', 'Solve', 'Close phase 2')
    steps = ('Replacements', 'Project', 'Candidates', 'Metrics', 'Solution')
    indices = dict(zip(actions, (0, 0, 1, 1, 2, 3, 4, 1)))

    def __init__(self, *, source, destination, recipe, network_url=None,
                 technology_labels=None, features_url=None, geo_timeout=None):
        context = get_context()
        features_url = context.features_url if features_url is None else features_url
        geo_timeout = context.features_timeout if geo_timeout is None else geo_timeout
        self.source, self.destination, self.recipe = map(Path, (source, destination, recipe))
        self.network_url = network_url
        self.technology_labels = dict(technology_labels or {})
        self.project = None
        self.busy = False
        self.task = None
        self.last_error = None
        self.candidates = self.metrics = self.solution = None
        self.status = widgets.HTML('Preview replacements or open the existing phase 2 study. Navigation does not run actions.')
        self.reapply = widgets.Checkbox(value=False, description='Back up and replace existing phase 2 inputs')
        self.parents = widgets.BoundedIntText(value=2, min=1, max=100, description='Parent set size')
        self.threshold = widgets.BoundedFloatText(value=2, min=0, max=1e12, description='Viewer threshold')
        self.group = widgets.Dropdown(options=('full', 'terrain_propagation'), value='terrain_propagation', description='Feature group')
        self.batch = widgets.BoundedIntText(value=20, min=1, max=10000, description='Batch size')
        self.timeout = widgets.BoundedFloatText(value=geo_timeout, min=1, max=100000, description='Features timeout')
        self.features = widgets.Text(value=features_url, description='Features URL')
        self.settings = widgets.Accordion(children=[widgets.VBox([
            self.reapply, self.parents, self.threshold, self.group, self.batch, self.timeout, self.features,
            widgets.HTML('Edit replacement SQL and connectivity in the recipe, then Preview and Prepare. '
                         'Settings apply to the next action; saved views retain their original data. '
                         'Feature changes require Compute metrics; parent changes require Solve. '
                         'Viewer threshold changes only presentation. No new sites are placed.')])])
        self.settings.set_title(0, 'Settings and arguments'); self.settings.selected_index = None
        self.views = [widgets.VBox() for _ in self.steps]
        self.tabs = widgets.Tab(children=self.views)
        for i, title in enumerate(self.steps): self.tabs.set_title(i, title)
        self.buttons = {}
        for action, title in zip(self.actions, self.titles):
            button = widgets.Button(description=title, layout=widgets.Layout(width='auto'))
            button.on_click(lambda _, action=action: self._click(action))
            self.buttons[action] = button
        self.widget = widgets.VBox([widgets.HTML('<h2>Hybrid replacement and Graph planning</h2><p>Each action replaces its tab output. '
            'Previous tabs remain inspectable snapshots; revisiting a tab does not rerun it.</p>'),
            widgets.HBox(list(self.buttons.values()), layout=widgets.Layout(flex_flow='row wrap')),
            self.status, self.settings, self.tabs])
        self._buttons()


    def _buttons(self):
        for action, button in self.buttons.items():
            button.disabled = self.busy or (action in {'saved', 'candidates', 'metrics', 'solve', 'close'} and self.project is None) or (action in {'prepare', 'open'} and self.project is not None)
        for setting in (self.reapply, self.parents, self.threshold, self.group, self.batch, self.timeout, self.features):
            setting.disabled = self.busy




    def _graph(self, report):
        view = VisNetworkView.from_candidates(report, title='Hybrid candidates', technology_labels=self.technology_labels)
        if self.metrics is not None:
            view._payload['network']['metrics'] = self.metrics.get('metrics', [])
        return view

    async def load_saved_results(self):
        """Retrieve existing server artifacts, without building, computing or solving."""
        if self.project is None: raise ValueError('Open phase 2 first.')
        status = await asyncio.to_thread(self.project.status)
        operations = status['operations']
        for name, index in (('get_candidate_edges', 2), ('get_metrics', 3), ('get_solution', 4)):
            if not operations.get('graph.' + name, {}).get('ready'): continue
            report = self._checked(await asyncio.to_thread(getattr(self.project.graph, name)))
            if index == 2: self.candidates = report; self._render(2, self._graph(report))
            elif index == 3:
                self.metrics = report
                if self.candidates is not None:
                    self._render(2, self._graph(self.candidates)); self._render(3, self._graph(self.candidates))
            else:
                self.solution = report; self._render_solution()

    def _render_solution(self):
        self._render(4, VisNetworkView(self.destination / 'result.json', title='Hybrid solution',
            solution_controls=True, edge_threshold=self.threshold.value, technology_labels=self.technology_labels))

    async def run(self, action):
        if action not in self.buttons: raise ValueError('Unknown hybrid panel action.')
        if self.buttons[action].disabled: return
        self.busy = True; self.last_error = None; self._buttons()
        self.tabs.selected_index = self.indices[action]
        self.status.value = 'Running: ' + escape(self.titles[self.actions.index(action)])
        try:
            if action == 'preview':
                report = await asyncio.to_thread(preview_replacements, self.source, recipe=self.recipe)
                self._render(0, show_replacement_preview(report))
            elif action == 'prepare':
                report = await asyncio.to_thread(prepare_derived_project, self.source, self.destination,
                    recipe=self.recipe, reapply=self.reapply.value)
                self._render(0, show_replacement_preview(report['selection_preview']))
                self.candidates = self.metrics = self.solution = None
                for i in (2, 3, 4): self.views[i].children = ()
            elif action == 'open':
                self.project = await asyncio.to_thread(open_source_example, self.destination.name,
                    workspace=self.destination.parent.parent, network_url=self.network_url,
                    features_from=self.source)
                await self.load_saved_results()
            elif action == 'saved': await self.load_saved_results()
            elif action == 'candidates':
                report = self._checked(await asyncio.to_thread(self.project.graph.build_candidate_edges, preserve_existing=False))
                self.candidates = report; self.metrics = self.solution = None
                self._render(2, self._graph(report))
                for i in (3, 4): self.views[i].children = ()
            elif action == 'metrics':
                self.candidates = self._checked(await asyncio.to_thread(self.project.graph.get_candidate_edges))
                self.metrics = self._checked(await asyncio.to_thread(compute_graph_metrics, self.project,
                    feature_group=self.group.value, geo_base_url=self.features.value, batch_size=self.batch.value,
                    geo_timeout=self.timeout.value))
                self.solution = None; self.views[4].children = ()
                self._render(2, self._graph(self.candidates)); self._render(3, self._graph(self.candidates))
            elif action == 'solve':
                self.solution = self._checked(await asyncio.to_thread(self.project.graph.solve,
                    max_edge_metric=None, parent_set_size=self.parents.value))
                self._render_solution()
            elif action == 'close':
                await asyncio.to_thread(self.project.close); self.project = None
            self.status.value = 'Completed: ' + escape(self.titles[self.actions.index(action)]) + '. Earlier views are snapshots, not rollback points.'
        except Exception as exc:
            self.last_error = exc
            if action == 'prepare' and isinstance(exc, ReplacementSetError) and str(exc).startswith('Prepared inputs differ'):
                message = ('Phase 2 already contains a different or incomplete prepared study. '
                           'To keep it, click Open phase 2. To apply this recipe, expand Settings and arguments, '
                           'check Back up and replace existing phase 2 inputs, then click Prepare phase 2 again. '
                           'No files were replaced by this attempt.')
            elif action in {'prepare', 'preview'} and isinstance(exc, ReplacementSetError):
                message = str(exc)
            else:
                message = error_message(exc, 'The action could not complete. Check project status and saved outputs before retrying.')
            self.status.value = escape(message)
        finally:
            self.busy = False; self._buttons()
