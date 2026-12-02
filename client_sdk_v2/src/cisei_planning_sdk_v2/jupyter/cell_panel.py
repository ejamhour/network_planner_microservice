"""Optional notebook controller; planning stays in the existing SDK/server calls."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import json
from html import escape

import ipywidgets as widgets
from IPython.display import display

from .cell import CellLinkInspector, compute_cell_metrics, _CellCandidatesView, show_cell_candidates, show_cell_solution
from .feedback import error_message
from .replanning import _example_client, _open_local_project


class CellPlanningPanel:
    """One initialization cell, explicit actions, revisitable replaceable outputs.

    Constructing/displaying/navigating makes no network requests. Open reuses
    the original example project identity, inputs, cache and saved results.
    """
    steps = ('Project', 'Candidates', 'Tuning', 'Metrics', 'Solution', 'Inspection', 'Close')
    action_steps = {'open': 0, 'reset': 1, 'candidates': 1, 'tune': 2,
                    'metrics': 3, 'solve': 4, 'inspect': 5, 'close': 6, 'recover': 0}

    def __init__(self, project=None, *, workspace=None, network_url=None,
                 features_url='http://features:8080',
                 project_name='v2_example_1_lte_planning', feature_group='full',
                 batch_size=None, geo_timeout=120.0, degree=None, parent_set_size=2,
                 allow_tuning=True):
        self.workspace, self.network_url, self.features_url = workspace, network_url, features_url
        self.project_name = project_name
        self.allow_tuning = allow_tuning
        self._metrics_settings_dirty = False
        self.project = project
        self._external_project = project is not None
        self._opened = project is not None
        self.candidates = self.metrics = self.solution = self.inspector = None
        self.busy = False
        self.pending_operation = None
        self.last_error = None
        self.task = None
        self.last_success = None
        self.result_records = {}
        self.run_summary = widgets.HTML()
        self._candidate_settings_dirty = False
        self.distance = widgets.Text(description='Distance cap (m)', placeholder='Blank = no cap', style={'description_width': 'initial'})
        self.degree = widgets.Text(value='' if degree is None else str(degree), description='Candidates / client', placeholder='Blank = no cap', style={'description_width': 'initial'})
        self.sector_aware = widgets.Checkbox(value=True, description='Use sector geometry')
        self.step_deg = widgets.BoundedFloatText(value=5, min=.1, max=360, description='Rotation step (°)', style={'description_width': 'initial'})
        self.parent_count = widgets.BoundedIntText(value=parent_set_size, min=1, max=100, description='Parent set size', style={'description_width': 'initial'})
        self.threshold = widgets.BoundedFloatText(value=2, min=0, max=1e12, description='Initial edge threshold', style={'description_width': 'initial'})
        self.feature_address = widgets.Text(value=features_url, description='Features URL', style={'description_width': 'initial'}, layout=widgets.Layout(width='95%'))
        self.feature_group = widgets.Dropdown(options=('full', 'terrain_propagation'), value=feature_group, description='Feature group', style={'description_width': 'initial'})
        self.batch_size = widgets.Text(value='' if batch_size is None else str(batch_size), description='Metric batch size', placeholder='Blank = one request', style={'description_width': 'initial'})
        self.geo_timeout = widgets.BoundedFloatText(value=geo_timeout, min=1, max=100000, description='Features timeout (s)', style={'description_width': 'initial'})
        self.settings = widgets.Accordion(children=[widgets.VBox([
            widgets.HBox([self.distance, self.degree]), self.sector_aware,
            widgets.HBox([self.step_deg, self.parent_count]), self.threshold, self.feature_address,
            self.feature_group, widgets.HBox([self.batch_size, self.geo_timeout]),
            widgets.HTML('Settings affect the next explicit action, not an existing saved result. '
                         'Changing candidate filters requires rebuilding candidates; changing parent set size requires Solve. '
                         'The viewer threshold changes presentation only.')])])
        self.settings.set_title(0, 'Settings and arguments')
        self.settings.selected_index = None
        self.status = widgets.HTML('Project supplied by the opening cell. Ready for planning.' if self._external_project else 'Ready to open the existing LTE project. Navigation does not run planning.')
        self.candidate_step = 1
        self.views = [widgets.VBox() for _ in self.steps]
        self.outputs = [widgets.Output(layout=widgets.Layout(width='100%')) for _ in self.steps]
        self.badges = [widgets.HTML('Not run yet.') for _ in self.steps]
        self.help = [widgets.HTML() for _ in self.steps]
        self.tabs = widgets.Tab(children=[widgets.VBox([self.badges[i], self.help[i], self.outputs[i], self.views[i]]) for i in range(len(self.steps))])
        for i, name in enumerate(self.steps): self.tabs.set_title(i, name)
        labels = {'open': 'Open / resume', 'reset': 'Reset orientations', 'candidates': 'Build candidates',
                  'tune': 'Tune sectors', 'metrics': 'Compute metrics', 'solve': 'Solve',
                  'inspect': 'Inspect links', 'close': 'Close project', 'recover': 'Recover output'}
        self.buttons = {}
        for name, label in labels.items():
            button = widgets.Button(description=label, layout=widgets.Layout(width='auto'))
            button.on_click(lambda _, action=name: self._click(action))
            self.buttons[name] = button
        self.widget = widgets.VBox([
            widgets.HTML('<h2>LTE planning panel</h2><p>Choose an action above; revisit results in the tabs below. '
                         'A rerun replaces its output. Earlier outputs remain snapshots, not rollback points.</p>'),
            widgets.HBox([button for name, button in self.buttons.items() if (name != 'open' or not self._external_project) and (self.allow_tuning or name not in {'tune', 'reset'})], layout=widgets.Layout(flex_flow='row wrap')),
            self.status, self.run_summary, self.settings, self.tabs])
        for setting in (self.distance, self.degree, self.sector_aware, self.step_deg, self.parent_count, self.threshold, self.feature_address, self.feature_group, self.batch_size, self.geo_timeout):
            setting.observe(self._settings_changed, names='value')
        self._help()
        self._buttons()
        self._update_summary()

    def _action_arguments(self, action):
        if action in {'reset', 'candidates', 'tune'}:
            arguments = self._options()
            if action == 'tune': arguments['step_deg'] = self.step_deg.value
            return arguments
        if action == 'metrics': return self._metric_arguments()
        if action == 'solve': return {'parent_set_size': self.parent_count.value, 'initial_edge_threshold': self.threshold.value}
        if action == 'inspect': return {'features_url': self.feature_address.value}
        if action == 'recover': return {'operation_id': self.pending_operation}
        return {}

    def _metric_arguments(self):
        value = self.batch_size.value.strip()
        size = None if not value else int(value)
        if size is not None and size <= 0:
            raise ValueError('Metric batch size must be positive or blank.')
        return dict(geo_base_url=self.feature_address.value, feature_group=self.feature_group.value,
                    geo_timeout=self.geo_timeout.value, batch_size=size)

    def _batch_progress(self, report):
        batch = report.get('batch', {})
        self.outputs[3].append_stdout(f"Saved features: {batch.get('next_offset', '?')}/{batch.get('total_links', '?')} links processed\n")

    def _record_success(self, action, index, arguments, *, saved=False, partial=False):
        record = dict(action=action, arguments=deepcopy(arguments), saved=saved,
                      partial=partial, outdated=False,
                      time=datetime.now(timezone.utc).isoformat(timespec='seconds'))
        self.result_records[index] = record
        self.last_success = deepcopy(record)
        self._update_summary()

    def _update_summary(self):
        last = self.last_success
        if last is None:
            text = '<strong>Run summary</strong> · No successful action in this panel yet.'
        else:
            arguments = escape(json.dumps(last['arguments'], sort_keys=True))
            text = (f"<strong>Run summary</strong> · Last successful action: {escape(last['action'])} "
                    f"({escape(last['time'])}) · Arguments: <code>{arguments}</code>")
            if last['saved']:
                text += ' · Retrieved saved results; original computation arguments are unavailable.'
        states = []
        for index, record in sorted(self.result_records.items()):
            state = 'Outdated' if record['outdated'] else 'Partial' if record['partial'] else 'Current'
            if record['saved']: state += ' (saved)'
            states.append(f'{escape(self.steps[index])}: <strong>{state}</strong>')
        if states: text += '<br>' + ' · '.join(states)
        self.run_summary.value = text

    async def load_saved_results(self):
        """Retrieve existing reports for the supplied project without recomputing."""
        if not self._opened:
            raise ValueError('Run the opening cell before loading saved results.')
        if self.busy:
            raise ValueError('Wait for the current panel action to finish.')
        self.busy = True
        self._buttons()
        try:
            await self._restore_views()
            self._mark(0, f'Using the project opened above: {self.project.path}')
            self.status.value = 'Saved results loaded. Choose an action or revisit a tab.'
            self._record_success('Load saved results', 0, {}, saved=True)
        finally:
            self.busy = False
            self._buttons()

    def _ipython_display_(self):
        display(self.widget)

    def _help(self):
        texts = [
            ('Project opened in the cell above' if self._external_project else 'Open the project', 'open_source_example(project_name, workspace=..., network_url=...)',
             'Create/recover project identity, sync inputs, validate, compile if needed, restore saved state and activate. '
             'Both notebook versions use the same project identity and saved files. Run planning from one notebook at a time. '
             'Open also retrieves saved candidates, metrics and solution when those stages are ready; no algorithms rerun.'),
            ('Candidates and reset', f'project.cell.build_candidate_edges(sector_aware={self.sector_aware.value}, limit_m={self.distance.value or "None"}, degree={self.degree.value or "None"})',
             'Connected LTE source interfaces are paired with compatible unconnected clients. '
             'Distance is in metres; degree keeps the nearest eligible serving interfaces per client. Blank means no limit; zero keeps no links. This is not sector capacity. '
             'Reset calls remove_sector_orientations(): restore original input placements and rebuild, not undo only the last rotation. '
             'Reset/rebuild invalidates downstream readiness. It does not delete cached physical features.'),
            ('Tune sectors', f'project.cell.apply_sector_orientations(step_deg={self.step_deg.value}, sector_aware={self.sector_aware.value}, limit_m={self.distance.value or "None"}, degree={self.degree.value or "None"})',
             'Only auto_tune profiles may rotate. A common tower offset is selected to improve geometric coverage and balance. '
             'This is not RF optimization. No better offset means orientations stay unchanged. '
             'The graph below uses the returned effective orientations; metrics and solution must be refreshed.'),
            ('Compute or inspect saved metrics', f'compute_cell_metrics(project, feature_group={self.feature_group.value!r}, batch_size={self.batch_size.value or None}, geo_timeout={self.geo_timeout.value})',
             'The metric determines required features. Select a compatible group; group-specific caches are automatic. Networking reuses matching saved physical features or calls Features. Batches save progress before continuing. '
             'The SDK automatically saves cache and planning checkpoints. Costs recreate the graph here and in the latest Candidates or Tuning tab, '
             'rather than printing a JSON table. Partial results do not enable Solve. '
             'Opening an existing project uses get_metrics() to retrieve saved costs without recomputing.'),
            ('Solve and review', f'project.cell.solve(parent_set_size={self.parent_count.value}); show_cell_solution(project, solution, edge_threshold={self.threshold.value})',
             'Solve selects links and saves result.json. Parent set size controls retained parents. '
             'The solution viewer permits preferred/alternate parent inspection and an editable edge-metric threshold. '
             'Threshold changes recolor edges and rebuild evaluation locally; saved node rank remains separate.'),
            ('Inspect a link', 'CellLinkInspector(project, candidates, solution, features_url=Features_URL)',
             'Choose candidate or selected links, then Inspect to request a profile/map/features. '
             'Requires cisei-features-sdk and working ipywidgets rendering. For VBox(...) text, refresh JupyterLab '
             'or enable the Microsoft Jupyter extension in VS Code. Terminal setup: '
             'bash .devcontainer/install-notebook-tools.sh. This step does not solve the plan.'),
            ('Close and reopen', 'project.close()',
             'Explicitly releases resources and deletes temporary server storage only after verifying local output delivery. '
             'Saved inputs/results stay local. The top Close button is the explicit close action. '
             'After closing, rerun the opening cell and recreate the panel. If delivery fails, use Recover output before retrying planning or closing.')]
        for widget, (title, command, explanation) in zip(self.help, texts):
            widget.value = (f'<details><summary><strong>{escape(title)} — commands and help</strong></summary>'
                            f'<pre>{escape(command)}</pre><p>{escape(explanation)}</p></details>')

    def _settings_changed(self, change):
        self._help()
        if self.project is not None and change['owner'] in (self.distance, self.degree, self.sector_aware) and self.candidates is not None:
            self._candidate_settings_dirty = True
            self._mark(1, 'Requested filters changed. Build candidates or tune before computing costs.', stale=True)
            for index in (3, 4, 5): self._mark(index, 'Requested filters changed; the displayed result uses the previous settings.', stale=True)
        elif change['owner'] is self.parent_count and self.solution is not None:
            self._mark(4, 'Parent set size changed. Solve again to use the new setting.', stale=True)
        if self.metrics is not None and change['owner'] in (self.feature_group, self.feature_address):
            self._metrics_settings_dirty = True
            for index in (3, 4): self._mark(index, 'Feature source/group changed. Compute metrics again before solving.', stale=True)
        self._buttons()

    def _buttons(self):
        active = self.project is not None and self._opened
        graph = active and self.candidates is not None
        complete = self.metrics is not None and self.metrics.get('valid') and self.metrics.get('complete')
        allowed = {'open': not self._opened and not self._external_project, 'reset': graph and self.allow_tuning, 'candidates': active, 'tune': graph and self.allow_tuning,
                   'metrics': graph and not self._candidate_settings_dirty, 'solve': active and bool(complete) and not self._candidate_settings_dirty and not self._metrics_settings_dirty, 'inspect': active and graph, 'close': self.project is not None,
                   'recover': self.project is not None and self.pending_operation is not None}
        for name, button in self.buttons.items():
            button.disabled = self.busy or not allowed[name] or (self.pending_operation is not None and name != 'recover')
        for setting in (self.distance, self.degree, self.sector_aware, self.step_deg, self.parent_count, self.threshold, self.feature_address, self.feature_group, self.batch_size, self.geo_timeout):
            setting.disabled = self.busy

    def _click(self, action):
        if self.busy or self.buttons[action].disabled: return
        try:
            self.task = asyncio.get_running_loop().create_task(self.run(action))
        except RuntimeError:
            self.status.value = 'Use this panel inside a running Jupyter kernel.'

    @staticmethod
    def _checked(report):
        if not report.get('valid', True):
            raise ValueError('; '.join(issue.get('message', issue.get('code', 'Operation failed')) for issue in report.get('issues', [])) or 'Operation failed')
        return report

    def _options(self):
        def optional(value, cast):
            if not value.strip(): return None
            parsed = cast(value)
            if parsed < 0: raise ValueError('Candidate limits must be nonnegative, or blank for no limit.')
            return parsed
        return dict(sector_aware=self.sector_aware.value,
                    limit_m=optional(self.distance.value, float), degree=optional(self.degree.value, int))

    def _render(self, index, view):
        # Update widget models directly: async results do not depend on a cell's
        # current IOPub parent message or on which tab is selected.
        if hasattr(view, 'widget'):
            widget = view.widget
        elif hasattr(view, '_repr_html_'):
            widget = widgets.HTML(value=view._repr_html_())
        else:
            widget = widgets.HTML(value=escape(str(view)))
        self.views[index].children = (widget,)

    def _show_costs(self, report, output_index):
        # Panel widgets own their output. The ordinary notebook helper uses a
        # global per-project display registry, which may belong to another cell.
        self._checked(report)
        if self.candidates is None:
            raise ValueError('Load candidates before displaying link costs.')
        keys = ('project_id', 'input_revision', 'input_hash')
        if any(report.get(key) != self.candidates.get(key) for key in keys):
            raise ValueError('These metrics belong to different project inputs. Retrieve current candidates and metrics.')
        view = _CellCandidatesView(self.candidates)
        view.set_metrics(report)
        self._render(self.candidate_step, view)
        if output_index != self.candidate_step:
            self._render(output_index, view)
        count = len(report.get('metrics', []))
        self.outputs[output_index].append_stdout(
            f'Graph recreated with {count} saved link costs. Click a link and expand Metrics.\n')

    def _mark(self, index, message, *, stale=False):
        self.badges[index].value = ('<strong>Outdated.</strong> ' if stale else '') + escape(message)
        self.tabs.set_title(index, self.steps[index] + (' • outdated' if stale else ''))
        if index in self.result_records:
            self.result_records[index]['outdated'] = stale
            self._update_summary()

    def _invalidate(self, after):
        if after < 3: self.metrics = None
        if after < 4: self.solution = None
        for index in range(after + 1, 6):
            self._mark(index, 'An earlier step changed. Rerun the relevant action before using this result.', stale=True)
        # Earlier graphs remain inspectable snapshots. Live inspection must be recreated.
        self.outputs[5].clear_output(wait=False)
        self.views[5].children = ()

    async def _release_inspector(self):
        if self.inspector is not None:
            await asyncio.to_thread(self.inspector._close, None)
            self.inspector = None

    def _prepare_project(self):
        client, folder = _example_client(self.project_name, self.workspace, self.network_url)
        if not folder.is_dir():
            raise FileNotFoundError(f'Existing project folder not found: {folder}')
        if self.project is None:
            self.project = _open_local_project(client, folder)
        self._checked(self.project.sync())
        self._checked(self.project.validate())
        operations = self.project.status(include_runtime=False)['operations']
        if operations['restore']['ready'] and (folder / 'outputs/planning/checkpoint.json').is_file():
            self._checked(self.project.restore())
            operations = self.project.status(include_runtime=False)['operations']
        if not operations['activate']['ready']: self._checked(self.project.build())
        self._checked(self.project.activate())
        return self.project

    async def _restore_views(self):
        status = await asyncio.to_thread(self.project.status)
        operations = status['operations']
        if operations.get('cell.get_candidate_edges', {}).get('ready'):
            self.candidates = self._checked(await asyncio.to_thread(self.project.cell.get_candidate_edges))
            self.candidate_step = 1
            self._render(1, show_cell_candidates(self.candidates))
            self._mark(1, 'Saved candidates restored without rebuilding.')
            self._record_success('Retrieve saved candidates', 1, {}, saved=True)
        if operations.get('cell.get_metrics', {}).get('ready'):
            self.metrics = self._checked(await asyncio.to_thread(self.project.cell.get_metrics))
            if self.candidates is not None:
                self._show_costs(self.metrics, 3)
            self._mark(3, 'Saved costs retrieved; no Features requests or metric computation.')
            self._record_success('Retrieve saved metrics', 3, {}, saved=True, partial=not self.metrics.get('complete'))
        if operations.get('cell.get_solution', {}).get('ready'):
            self.solution = self._checked(await asyncio.to_thread(self.project.cell.get_solution))
            self._render(4, show_cell_solution(self.project, self.solution, edge_threshold=self.threshold.value))
            self._mark(4, 'Saved solution restored without solving.')
            self._record_success('Retrieve saved solution', 4, {}, saved=True)

    async def run(self, action):
        """Execute one button action. Await directly for scripts/kernel tests."""
        if action not in self.action_steps: raise ValueError('Unknown panel action')
        if self.busy or self.buttons[action].disabled: return
        self.busy, self.last_error = True, None
        self._buttons()
        index = self.action_steps[action]
        self.tabs.selected_index = index
        self.outputs[index].clear_output(wait=False)
        self.views[index].children = ()
        self.status.value = f'Running: {escape(self.buttons[action].description)}…'
        try:
            arguments = self._action_arguments(action)
            if action == 'open':
                self.project = await asyncio.to_thread(self._prepare_project)
                self.outputs[index].append_stdout(f'Ready. Shared LTE project: {self.project.path}\n')
                for out in self.outputs[1:]: out.clear_output(wait=False)
                for view in self.views[1:]: view.children = ()
                await self._restore_views()
                self._opened = True
            elif action == 'recover':
                self._checked(await asyncio.to_thread(self.project.recover_operation, self.pending_operation))
                self._checked(await asyncio.to_thread(self.project.activate))
                self.pending_operation = None
                self.candidates = self.metrics = self.solution = None
                await self._restore_views()
                self._opened = True
                self.outputs[index].append_stdout('Saved outputs recovered without repeating the operation.\n')
            elif action in {'reset', 'candidates', 'tune'}:
                options = self._options()  # Validate controls before changing server state.
                await self._release_inspector()
                self._invalidate(1 if action != 'tune' else 2)
                self.candidates = None
                if action == 'reset':
                    self._checked(await asyncio.to_thread(self.project.cell.remove_sector_orientations))
                    self._checked(await asyncio.to_thread(self.project.cell.build_candidate_edges, **options))
                elif action == 'candidates': self._checked(await asyncio.to_thread(self.project.cell.build_candidate_edges, **options))
                else: tuning = self._checked(await asyncio.to_thread(self.project.cell.apply_sector_orientations, step_deg=self.step_deg.value, **options))
                self.candidates = self._checked(await asyncio.to_thread(self.project.cell.get_candidate_edges))
                self._candidate_settings_dirty = False
                self.candidate_step = index
                with self.outputs[index]:
                    view = show_cell_candidates(self.candidates, tuning=tuning if action == 'tune' else None)
                self._render(index, view)
                if action == 'tune': self._mark(1, 'Snapshot before tuning; current candidates are in Tuning.', stale=True)
                else: self.outputs[index].append_stdout('Original placements restored.\n' if action == 'reset' else 'Candidates built.\n')
            elif action == 'metrics':
                await self._release_inspector()
                self._invalidate(3)
                self.metrics = None
                metric_args = self._metric_arguments()
                if metric_args['batch_size'] is None:
                    self.metrics = self._checked(await asyncio.to_thread(self.project.cell.compute_metrics, **metric_args))
                else:
                    self.metrics = self._checked(await asyncio.to_thread(compute_cell_metrics, self.project, **metric_args, on_batch=self._batch_progress))
                self._metrics_settings_dirty = False
                self._show_costs(self.metrics, index)
                self.outputs[index].append_stdout('Costs saved. Inspect links in the graph below or revisit Candidates / Tuning.\n')
            elif action == 'solve':
                await self._release_inspector()
                self._invalidate(4)
                self.solution = None
                self.solution = self._checked(await asyncio.to_thread(self.project.cell.solve, parent_set_size=self.parent_count.value))
                self._render(index, show_cell_solution(self.project, self.solution, edge_threshold=self.threshold.value))
            elif action == 'inspect':
                await self._release_inspector()
                self.inspector = CellLinkInspector(self.project, self.candidates, self.solution, features_url=self.feature_address.value)
                self._render(index, self.inspector)
            elif action == 'close':
                await self._release_inspector()
                await asyncio.to_thread(self.project.close)
                self.project = None
                self._opened = False
                self._candidate_settings_dirty = False
                for i in range(6): self._mark(i, 'Saved display snapshot. Project closed; reopen before further work.', stale=True)
                self.candidates = self.metrics = self.solution = None
                self.outputs[index].append_stdout('Project closed. Server storage deleted; local files and displayed snapshots remain.\n')
            self._mark(index, 'Completed.' if action != 'metrics' or self.metrics.get('complete') else 'Partial costs; Solve remains disabled.')
            self._record_success(self.buttons[action].description, index, arguments,
                                 partial=action == 'metrics' and not self.metrics.get('complete'))
            self.status.value = 'Completed. Tabs can be revisited without rerunning any step.'
        except Exception as exc:
            self.last_error = exc
            self.pending_operation = getattr(exc, 'operation_id', None) or self.pending_operation
            message = str(exc) if isinstance(exc, ValueError) else error_message(exc, 'The action failed. Reopen or check the project status before retrying.')
            self._mark(index, message, stale=index in self.result_records)
            self.status.value = '<strong>Action did not complete.</strong> ' + escape(message)
        finally:
            self.busy = False
            self._buttons()
