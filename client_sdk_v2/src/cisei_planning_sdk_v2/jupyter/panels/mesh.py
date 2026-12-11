"""Mesh construction and final evaluation workflow using ordinary SDK actions."""
import asyncio
from html import escape

import ipywidgets as widgets

from .base import BasePlanningPanel
from ..feedback import error_message
from ..mesh import compute_mesh_metrics
from ..replanning import LinkInspectionAndReplanningControl
from ...ui import VisNetworkView, MeshExpansionView, PathEvaluationView


class MeshPlanningPanel(BasePlanningPanel):
    """Explicit Mesh actions on an already opened project; no constructor I/O."""

    steps = ('Configuration', 'Construction', 'Inspection', 'Candidates', 'Metrics',
             'Solution', 'Evaluation')
    action_steps = {'configuration': 0, 'construct': 1, 'retry': 1, 'inspect': 2,
                    'candidates': 3, 'metrics': 4, 'solve': 5, 'prune': 5,
                    'evaluate': 6, 'saved': 5, 'saved_evaluation': 6, 'recover': 1}
    operation_names = {'construct': 'mesh.add_repeaters', 'retry': 'mesh.add_repeaters',
        'inspect': 'mesh.path_options', 'candidates': 'mesh.build_candidate_edges',
        'metrics': 'mesh.compute_metrics', 'solve': 'mesh.solve',
        'prune': 'mesh.remove_unused_repeaters', 'evaluate': 'mesh.evaluate_paths'}

    def __init__(self, project, *, max_rounds=1, parent_candidates=2, corridor_m=1500.,
                 max_candidates=3, max_repeaters=2, segment_threshold=3.,
                 retry_rounds=3, retry_corridor_m=3000., retry_parents=3,
                 retry_repeaters=3, retry_threshold=4., batch_size=10,
                 parent_set_size=1, max_edge_metric=4., edge_threshold=3.):
        self.project = project
        self.busy = False
        self.task = None
        self.pending_operation = None
        self.inspector = None
        self.last_error = None
        self.results = {}
        self.readiness = None
        self.readiness_note = widgets.HTML('Checking saved project prerequisites enables available actions; no planning is started.')
        self.controls = {}
        def number(name, label, value, integer=False, minimum=0):
            cls = widgets.BoundedIntText if integer else widgets.BoundedFloatText
            control = cls(value=value, min=minimum, max=100000000,
                          description=label, style={'description_width': 'initial'})
            self.controls[name] = control
            return control
        construction = [number('max_rounds', 'Studies per call', max_rounds, True, 1),
            number('parent_candidates', 'Upstream candidates', parent_candidates, True, 1),
            number('corridor_m', 'Corridor (m)', corridor_m),
            number('max_candidates', 'Retained paths', max_candidates, True, 1),
            number('max_repeaters', 'Repeaters per path', max_repeaters, True),
            number('segment_threshold', 'Segment target', segment_threshold)]
        retry = [number('retry_rounds', 'Studies per retry', retry_rounds, True, 1),
            number('retry_corridor_m', 'Retry corridor (m)', retry_corridor_m),
            number('retry_parents', 'Retry upstream candidates', retry_parents, True, 1),
            number('retry_repeaters', 'Retry repeaters per path', retry_repeaters, True),
            number('retry_threshold', 'Retry segment target', retry_threshold)]
        final = [number('batch_size', 'Metric batch size', batch_size, True, 1),
            number('parent_set_size', 'Parent set size', parent_set_size, True, 1),
            number('max_edge_metric', 'Solve hard limit', max_edge_metric),
            number('edge_threshold', 'Viewer color threshold', edge_threshold)]
        self.symmetric = widgets.Checkbox(value=True, description='Assume symmetric Features')
        self.settings = widgets.Accordion(children=[widgets.VBox(construction+[self.symmetric]),
            widgets.VBox(retry), widgets.VBox(final)])
        for i, label in enumerate(('Construction settings', 'Wider search settings', 'Final metrics and solution')):
            self.settings.set_title(i, label)
        self.settings.selected_index = None
        self.views = [widgets.VBox() for _ in self.steps]
        self.badges = [widgets.HTML('Not loaded. Navigation does not run planning.') for _ in self.steps]
        self.tabs = widgets.Tab(children=[widgets.VBox([self.badges[i], self.views[i]]) for i in range(len(self.steps))])
        for i, name in enumerate(self.steps):
            self.tabs.set_title(i, name)
        self.status = widgets.HTML('Ready. Load saved views or choose an explicit planning action.')
        labels = {'configuration': 'Original equipment', 'construct': 'Add repeaters',
            'retry': 'Wider search', 'inspect': 'Inspect / replan link',
            'candidates': 'Build final candidates', 'metrics': 'Compute final metrics',
            'solve': 'Solve', 'prune': 'Remove unused repeaters',
            'evaluate': 'Evaluate paths', 'saved': 'Load saved network',
            'saved_evaluation': 'Load saved evaluation', 'recover': 'Recover output',
            'status': 'Refresh readiness'}
        self.buttons = {}
        for action, label in labels.items():
            button = widgets.Button(description=label, layout=widgets.Layout(width='auto'))
            button.on_click(lambda _, action=action: self._click(action))
            self.buttons[action] = button
        self.widget = widgets.VBox([widgets.HTML(
            '<h2>Mesh construction and evaluation</h2><p>Actions replace the corresponding tab. '
            'Button rows wrap to fit the screen; they do not imply a sequence. '
            'Enabled planning actions have their prerequisites available in the server state. '
            'Previous tabs are snapshots, not rollback points. Settings apply to the next action. '
            'Construction targets guide repeater search; the solve limit excludes links; '
            'the viewer threshold only colors links. Final candidates preserve accepted construction links. '
            'Full Features and compatible construction costs are reused. '
            'Path scores measure the worst load-weighted segment, not routing rank.</p>'),
            self.settings, widgets.HBox(list(self.buttons.values()), layout=widgets.Layout(flex_flow='row wrap')),
            self.status, self.readiness_note, self.tabs])
        self._buttons()

    def _ipython_display_(self):
        super()._ipython_display_()
        if self.readiness is None:
            self._click('status')

    async def _refresh_readiness(self):
        report = self._checked(await asyncio.to_thread(self.project.status))
        if not isinstance(report, dict) or not isinstance(report.get('operations'), dict):
            raise ValueError('Project readiness is unavailable. Use Refresh readiness before planning.')
        self.readiness = report['operations']
        blocked = []
        for action, operation in self.operation_names.items():
            card = self.readiness.get(operation, {})
            if not card.get('ready', False):
                reasons = '; '.join(row.get('message', '') for row in card.get('requires', [])) or 'Not available in the current project state.'
                blocked.append(f"{self.buttons[action].description}: {reasons}")
        self.readiness_note.value = ('<details><summary>Unavailable actions and prerequisites</summary><ul>' +
            ''.join('<li>'+escape(line)+'</li>' for line in blocked) + '</ul></details>') if blocked else 'All planning prerequisites are available.'

    def _buttons(self):
        for action, button in self.buttons.items():
            button.disabled = self.busy or (action == 'recover' and self.pending_operation is None)
            if action in self.operation_names:
                card = (self.readiness or {}).get(self.operation_names[action], {})
                button.disabled = button.disabled or not card.get('ready', False)
                button.tooltip = '; '.join(row.get('message', '') for row in card.get('requires', [])) or (
                    'Ready in the current project state.' if card.get('ready') else 'Refresh project readiness first.')
        for control in [*self.controls.values(), self.symmetric]:
            control.disabled = self.busy
        if self.inspector is not None:
            self.inspector._buttons()
            if self.busy:
                for button in self.inspector.buttons.values():
                    button.disabled = True
                self.inspector.inspector.inspect.disabled = True

    def _progress(self, report):
        fields = ('stage', 'connected', 'required', 'pending', 'repeaters', 'steps',
                  'source', 'destination', 'attempt', 'attempts', 'retry_profile')
        self.status.value = escape(' · '.join(f'{k}: {report[k]}' for k in fields if report.get(k) is not None))

    async def run(self, action):
        if self.busy:
            return
        if self.inspector is not None and (self.inspector.busy or
                (action not in ('inspect', 'saved', 'saved_evaluation', 'configuration', 'status') and
                 (self.inspector.proposal_id is not None or self.inspector.pending_operation is not None))):
            self.status.value = 'Finish, apply, discard or recover the link proposal before another planning action.'
            return
        self.busy = True
        self.last_error = None
        self._buttons()
        index = self.action_steps.get(action, 0)
        if action != 'status':
            self.tabs.selected_index = index
        self.status.value = escape(self.buttons[action].description + '…')
        values = {key: control.value for key, control in self.controls.items()}
        try:
            if action == 'status':
                await self._refresh_readiness()
                self.status.value = 'Readiness refreshed. Enabled planning actions can run without repeating earlier steps.'
                return
            if action in self.operation_names:
                await self._refresh_readiness()
                card = self.readiness.get(self.operation_names[action], {})
                if not card.get('ready', False):
                    raise ValueError('; '.join(row.get('message', '') for row in card.get('requires', [])) or 'Action is not ready.')
            mesh = self.project.mesh
            report = None
            if action == 'configuration':
                view = VisNetworkView.from_configuration(self.project)
            elif action in ('construct', 'retry'):
                options = {k: values[k] for k in ('max_rounds', 'parent_candidates', 'corridor_m',
                                                  'max_candidates', 'max_repeaters', 'segment_threshold')}
                if action == 'retry':
                    options.update(max_rounds=values['retry_rounds'], corridor_m=values['retry_corridor_m'],
                        parent_candidates=values['retry_parents'], max_repeaters=values['retry_repeaters'],
                        segment_threshold=values['retry_threshold'])
                report = self._checked(await asyncio.to_thread(mesh.add_repeaters,
                    **options, assume_symmetric_features=self.symmetric.value, on_progress=self._progress))
                view = MeshExpansionView.from_project(self.project)
            elif action == 'inspect':
                if self.inspector is None:
                    self.inspector = LinkInspectionAndReplanningControl(self.project)
                view = self.inspector
            elif action == 'candidates':
                report = self._checked(await asyncio.to_thread(mesh.build_candidate_edges, preserve_existing=True))
                view = VisNetworkView.from_candidates(report, project=self.project)
            elif action == 'metrics':
                report = self._checked(await asyncio.to_thread(compute_mesh_metrics,
                    self.project, feature_group='full', batch_size=values['batch_size'],
                    on_batch=lambda report: self._progress({'stage': 'metrics',
                        'steps': report.get('computed', report.get('batch_offset', 'batch saved'))})))
                view = widgets.HTML('Final link metrics saved. Compatible construction costs were reused. '
                                    'Build candidates or solve to inspect the updated graph.')
            elif action in ('solve', 'prune', 'saved'):
                if action == 'solve':
                    report = self._checked(await asyncio.to_thread(mesh.solve,
                        parent_set_size=values['parent_set_size'], max_edge_metric=values['max_edge_metric']))
                elif action == 'prune':
                    report = self._checked(await asyncio.to_thread(mesh.remove_unused_repeaters))
                view = VisNetworkView.from_project(self.project, solution_controls=True,
                                                    edge_threshold=values['edge_threshold'])
            elif action in ('evaluate', 'saved_evaluation'):
                if action == 'evaluate':
                    report = self._checked(await asyncio.to_thread(mesh.evaluate_paths,
                        path_metric='max_load_weighted_path', network_metric='default_network'))
                view = PathEvaluationView(report if report is not None else self.project)
            elif action == 'recover':
                report = self._checked(await asyncio.to_thread(self.project.recover_operation, self.pending_operation))
                self._checked(await asyncio.to_thread(self.project.activate))
                self.pending_operation = None
                view = MeshExpansionView.from_project(self.project)
            else:
                raise ValueError('Unknown Mesh panel action')
            if isinstance(view, widgets.Widget):
                self.views[index].children = (view,)
            else:
                self._render(index, view)
            self.results[action] = report
            for i, badge in enumerate(self.badges):
                if i != index and i != 0 and self.views[i].children and action not in (
                        'configuration', 'inspect', 'saved', 'saved_evaluation'):
                    badge.value = 'Earlier snapshot; load or rerun this step to refresh.'
            self.badges[index].value = 'Loaded saved output.' if action.startswith('saved') else 'Completed.'
            self.status.value = 'Completed. Revisit tabs without rerunning their actions.'
        except Exception as exc:
            self.last_error = exc
            if action == 'status':
                self.readiness = None
            self.pending_operation = getattr(exc, 'operation_id', None) or self.pending_operation
            message = str(exc) if isinstance(exc, ValueError) else error_message(exc, 'Action failed. Check project status before retrying.')
            self.status.value = escape(message)
            self.badges[index].value = 'Action failed; any previous display is an earlier snapshot.'
        finally:
            if action in self.operation_names or action == 'recover':
                try:
                    await self._refresh_readiness()
                except Exception:
                    self.readiness = None
                    self.readiness_note.value = 'Could not refresh prerequisites. Use Refresh readiness before further planning.'
            self.busy = False
            self._buttons()
