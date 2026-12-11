"""Manual source/parent selection over public SDK calls and delivered artifacts.

The server owns eligibility, parameter validation, search and application.
This control keeps next-request configuration and renders a single saved link
proposal. Apply/Discard never launch another search. HTML remains read-only.
"""
from copy import deepcopy
from html import escape
import json
from math import hypot, isfinite
import os
from pathlib import Path
from uuid import uuid4

import ipywidgets as widgets
from IPython.display import display

from ..context import context_for
from ..ui import VisNetworkView
from ..errors import SavedArtifactsUnavailable
from ..output_delivery import _destination
from .opening import OpeningProgress, prepare_worker, show_activation_timings
from .feedback import debug_enabled, debug_traceback, error_message, install_notebook_feedback


def _example_client(project_name, workspace, network_url, timeout=None):
    from .. import PlanningClient
    install_notebook_feedback()
    if workspace is None:
        configured = os.environ.get('CISEI_EXAMPLES_WORKSPACE')
        locations = [Path(configured)] if configured else [Path.cwd(), Path.cwd().parent, Path.cwd() / 'examples_v2']
        workspace = next((path.resolve() for path in locations if (path / 'projects' / project_name).is_dir()), None)
        if workspace is None:
            raise FileNotFoundError('Example workspace not found. Pass workspace=your_examples_folder.')
    client = PlanningClient(network_url,
                            workspace=workspace, timeout=timeout)
    return client, client.workspace / 'projects' / project_name


def open_example(project_name, *, workspace=None, network_url=None):
    """Locate a prepared Mesh example and open its saved state."""
    client, folder = _example_client(project_name, workspace, network_url)
    return open_saved_project(client, folder)


def open_source_example(project_name, *, workspace=None, network_url=None, timeout=None, features_from=None):
    """Open a source example, validate/compile inputs and activate; timeout is HTTP seconds."""
    progress = OpeningProgress()
    with progress.stage('Locate workspace and configure client'):
        client, folder = _example_client(project_name, workspace, network_url, timeout=timeout)
    with progress.stage('Open or resume project storage'):
        project = _open_local_project(client, folder)
    with progress.stage('Synchronize declared input files'):
        LinkReplanningControl._checked(project.sync())
    with progress.stage('Validate project inputs'):
        LinkReplanningControl._checked(project.validate())
    _restore_or_build_source_project(project, folder, features_from=features_from, progress=progress)
    progress.finish(project)
    return project


def _restore_or_build_source_project(project, folder, *, features_from=None, progress=None):
    """Recover disposable saved outputs while retaining authoritative inputs."""
    owned_progress = progress is None
    progress = progress or OpeningProgress(debug=context_for(project).debug)
    with progress.stage('Check saved project availability'):
        operations = project.status(include_runtime=False)['operations']
    recoverable = {'no_saved_artifacts', 'saved_artifact_missing',
                   'incomplete_saved_checkpoint', 'invalid_saved_checkpoint',
                   'invalid_saved_artifact', 'invalid_saved_compilation'}
    if operations['restore']['ready']:
        saved = any((folder / name).is_file() for name in (
            'outputs/planning/checkpoint.json', 'restore-inventory.json',
            'compiled_scenario.json', 'outputs/features/index.json'))
        try:
            report = None
            if saved:
                with progress.stage('Restore saved compilation, network and Features cache'):
                    report = project.restore()
            elif features_from is not None:
                with progress.stage('Restore Features cache from the source project'):
                    report = project.restore_features_from(features_from)
            if report is not None:
                issues = report.get('issues', [])
                if report.get('valid') is False and issues and all(
                        item.get('code') in recoverable for item in issues):
                    print('Saved outputs are incomplete. Rebuilding from project inputs…', flush=True)
                else:
                    LinkReplanningControl._checked(report)
        except (SavedArtifactsUnavailable, FileNotFoundError):
            print('Saved outputs are missing. Rebuilding from project inputs…', flush=True)
        with progress.stage('Recheck saved project availability'):
            operations = project.status(include_runtime=False)['operations']
    if not operations['activate']['ready']:
        with progress.stage('Back up previous generated outputs'):
            _backup_generated_outputs(folder)
        with progress.stage('Compile project inputs'):
            LinkReplanningControl._checked(project.build())
    prepare_worker(project, progress)
    with progress.stage('Activate and load the saved planning state'):
        activation = LinkReplanningControl._checked(project.activate())
    show_activation_timings(activation, progress)
    if owned_progress:
        progress.finish(project)


def _backup_generated_outputs(folder):
    """Keep previous outputs out of the new build, without deleting user data."""
    sources = [_destination(folder, name) for name in ('compiled_scenario.json', 'result.json', 'outputs')]
    sources = [source for source in sources if source.exists()]
    if not sources:
        return
    backup = folder / '.outputs' / 'rebuild-backups' / uuid4().hex
    if backup.resolve() != backup.absolute() or not backup.resolve().is_relative_to(folder.resolve()):
        raise ValueError('Invalid generated-output backup path')
    backup.mkdir(parents=True)
    for source in sources:
        source.rename(backup / source.name)
    print(f'Previous generated outputs preserved in {backup}', flush=True)


def close_project_control(project, *, control=None):
    """An explicit close button, separate from planning and its decisions."""
    button = widgets.Button(description='Close project')
    status = widgets.Label()
    def close(_):
        if control and (control.busy or control.proposal_id or control.pending_operation):
            status.value = 'Finish, apply, discard or recover the pending operation first.'
            return
        button.disabled = True
        status.value = 'Closing project…'
        try:
            project.close()
            if control:
                for action in control.buttons.values():
                    action.disabled = True
                control.source.disabled = control.parent.disabled = True
                for setting in control.controls.values():
                    setting.disabled = True
            status.value = 'Project closed. Remote storage deleted; saved files remain local.'
        except Exception as exc:
            button.disabled = False
            status.value = error_message(exc, 'Could not close the project. Check project status before trying again.')
            debug_traceback(control.debug if control else False)
    button.on_click(close)
    return widgets.VBox([button, status])


def _open_local_project(client, folder):
    folder = Path(folder)
    session = folder / '.session.json'
    metadata = json.loads(session.read_text(encoding='utf-8')) if session.is_file() else None
    mode = ('new' if metadata.get('state') == 'closed' else 'resume') if metadata else None
    project = client.project
    if project is None or project.path != folder.resolve():
        print('Opening saved project…', flush=True)
        project = client.open_project(folder, mode=mode)
    return project


def open_saved_project(client, folder):
    """Resume a saved Mesh project with stage-level elapsed-time feedback."""
    progress = OpeningProgress(debug=getattr(client, 'context', context_for(None)).debug)
    folder = Path(folder)
    with progress.stage('Open or resume project storage'):
        project = _open_local_project(client, folder)
    with progress.stage('Check saved project availability'):
        status = project.status(include_runtime=False)
    if status.get('pending_proposal', {}).get('state') == 'awaiting_decision':
        print('Recovering pending proposal. Decide first; local input edits are not synchronized yet.', flush=True)
        with progress.stage('Recover pending proposal outputs'):
            project.mesh.get_proposal()
    else:
        with progress.stage('Synchronize declared input files'):
            LinkReplanningControl._checked(project.sync())
    with progress.stage('Recheck saved project availability'):
        status = project.status(include_runtime=False)
    if status['operations']['restore']['ready']:
        archive = None if (folder / 'outputs/planning/checkpoint.json').exists() else folder / 'migration.zip'
        with progress.stage('Restore saved compilation, network and Features cache'):
            report = LinkReplanningControl._checked(project.restore(archive=archive))
            if not all(report['restored'][key] for key in ('compiled', 'features', 'planning')):
                raise ValueError('Saved project was not fully restored; inspect the restoration report')
    prepare_worker(project, progress)
    with progress.stage('Activate and load the saved planning state'):
        activation = LinkReplanningControl._checked(project.activate())
    show_activation_timings(activation, progress)
    with progress.stage('Read the saved network summary'):
        report = json.loads((folder / 'outputs/mesh_preparation.json').read_text(encoding='utf-8'))
        network = report['mesh_network']
        latest = network.get('latest_network', report)
        quality = network['quality']
    print(f"Ready: {len(latest['planned_nodes'])} interfaces, {len(latest['planned_edges'])} links; "
          f"{len(quality['disconnected'])} disconnected; {len(quality['segments_above_target'])} links above target.")
    progress.finish(project)
    return project


class LinkInspectionAndReplanningControl:
    def __init__(self, project, *, geo_base_url=None, geo_timeout=None, debug=False, **config):
        self.project, self.debug = project, debug
        self.geo_base_url = context_for(project).features_url if geo_base_url is None else geo_base_url
        self.geo_timeout = context_for(project).features_timeout if geo_timeout is None else geo_timeout
        self.pending_operation = None
        self.proposal_id = None
        self.busy = False
        self.last_report = None
        self.last_view = None
        self.last_error = None
        metadata = project.mesh.search_options()
        self.fields = metadata['fields']
        self.config = {**metadata['defaults'], **metadata['effective']}
        for name in ('parent_candidates', 'final_degree'):
            self.config.pop(name, None)
        self.source = widgets.Combobox(description='Node', ensure_option=False, continuous_update=True,
                                       layout=widgets.Layout(width='95%'))
        self.parent = widgets.Combobox(description='Parent', ensure_option=False, continuous_update=True,
                                       layout=widgets.Layout(width='95%'))
        self.parent_ids = {}
        self._parents_source = None
        self._saved_nodes = {}
        self._saved_planned = {}
        self._network_report = None
        self._displayed_pair = None
        self.planned_link = widgets.Dropdown(
            description='Planned link', options=[('Choose an existing planned link…', None)],
            value=None, style={'description_width': 'initial'}, layout=widgets.Layout(width='95%'))
        self.planned_link.observe(self._planned_link_changed, names='value')
        self.selection_status = widgets.HTML()
        from .cell import CellLinkInspector
        self.inspector = CellLinkInspector(project, {'candidate_edges': []},
            features_url=self.geo_base_url, features_timeout=self.geo_timeout, link_resolver=project.mesh.inspect_link)
        # The outer source/parent fields own selection; reuse the existing Features renderer.
        self.inspector.widget.children = (widgets.HBox([self.inspector.view, self.inspector.inspect, self.inspector.release]),
                                          self.inspector.status, self.inspector.output)
        self.parent.observe(self._inspection_selection, names='value')
        self.status = widgets.HTML()
        self.budget = widgets.HTML()
        self.summary = widgets.HTML()
        self.link_view = widgets.HTML()
        self.network_view = widgets.HTML()
        self.proposal_view = widgets.Accordion(children=[self.link_view])
        self.proposal_view.set_title(0, 'Previous search result — independent of the selected link')
        self.proposal_view.selected_index = None
        self.controls = {}
        labels = {'max_repeaters': 'Repeaters', 'segment_threshold': 'Quality target',
                  'hard_limit': 'Hard limit',
                  'corridor_m': 'Corridor (m)', 'sector_count': 'Sectors', 'sector_poles': 'Poles/sector'}
        for name, label in labels.items():
            field = self.fields[name]
            cls = widgets.IntText if field.get('type') == 'integer' else widgets.FloatText
            value = self.config[name] if self.config[name] is not None else self.config['segment_threshold']
            control = cls(value=value, description=label, style={'description_width': '110px'},
                          layout=widgets.Layout(width='240px'))
            control.observe(lambda change, key=name: self._setting_changed(key, change['new']), names='value')
            self.controls[name] = control
        self.buttons = {}
        for label, action in [('Propose', self.propose), ('Apply', self.apply), ('Discard', self.discard),
                              ('Refresh / recover', self.recover), ('Show current network', self.show_network)]:
            button = widgets.Button(description=label, layout=widgets.Layout(width='auto'))
            button.on_click(lambda _, fn=action: self._click(fn))
            self.buttons[label] = button
        self.source.observe(self._source_changed, names='value')
        details = widgets.Accordion(children=[self.summary])
        details.set_title(0, 'Effective settings for the next proposal')
        details.selected_index = None
        inspection = widgets.Accordion(children=[self.inspector.widget])
        inspection.set_title(0, 'Inspect selected link — independent of Propose')
        inspection.selected_index = None
        self.widget = widgets.VBox([widgets.HTML(
            '<p>Select an existing planned link, or choose a Node and then a Parent. '
            'Parents are ordered by distance; preferred and secondary parents are marked. '
            'Selection alone does not inspect Features or start a search.</p>'),
            self.planned_link, self.source, self.parent, self.selection_status, widgets.HBox(list(self.controls.values())[:3]),
            widgets.HBox(list(self.controls.values())[3:]), self.budget, details,
            inspection, widgets.HBox(list(self.buttons.values())), self.status,
            self.network_view, self.proposal_view])
        self.change_config(**config)
        self.refresh()

    def _ipython_display_(self):
        display(self.widget)

    @staticmethod
    def _checked(report):
        if isinstance(report, dict) and report.get('valid') is False:
            raise ValueError('; '.join(item['message'] for item in report.get('issues', [])))
        return report

    def _message(self, message):
        self.status.value = '<p>' + escape(message) + '</p>'

    def _buttons(self):
        locked = self.busy or self.proposal_id is not None or self.pending_operation is not None
        self.buttons['Propose'].disabled = locked or not self.inspector.link.value
        self.inspector.inspect.disabled = self.busy or not self.inspector.link.value
        self.buttons['Apply'].disabled = self.busy or self.proposal_id is None
        self.buttons['Discard'].disabled = self.busy or self.proposal_id is None
        self.buttons['Refresh / recover'].disabled = self.busy
        self.buttons['Show current network'].disabled = self.busy
        self.source.disabled = self.parent.disabled = locked
        self.planned_link.disabled = locked
        for control in self.controls.values():
            control.disabled = locked

    def _click(self, action):
        if self.busy:
            return
        self.busy = True
        self._buttons()
        try:
            self.last_error = None
            action()
        except Exception as exc:
            self.last_error = exc
            self.pending_operation = getattr(exc, 'operation_id', None) or self.pending_operation
            self._message(error_message(exc, 'The operation could not complete. Check project status before retrying.',
                                        recovery='use Refresh / recover before retrying'))
            debug_traceback(self.debug)
        finally:
            self.busy = False
            self._buttons()

    def change_config(self, **values):
        """Update the next request only; the server validates when proposing."""
        unknown = set(values) - self.config.keys()
        if unknown:
            raise ValueError(f'Unknown link search settings: {sorted(unknown)}')
        self.config.update(deepcopy(values))
        self._updating_controls = True
        try:
            for name, control in self.controls.items():
                value = self.config[name] if self.config[name] is not None else self.config['segment_threshold']
                if control.value != value:
                    control.value = value
        finally:
            self._updating_controls = False
        excluded = len(set(self.config['sector_exclusions']))
        active = self.config['sector_count'] - excluded
        poles = self.config['sector_poles']
        self.budget.value = (f'<p>{active} active sectors × {poles} poles: up to {active * poles} '
                             'candidate poles per expansion. Bands distribute this budget.</p>')
        self.summary.value = '<pre>' + escape(json.dumps(self.config, indent=2)) + '</pre>'
        return deepcopy(self.config)

    def _setting_changed(self, name, value):
        if not getattr(self, '_updating_controls', False):
            try:
                self.change_config(**{name: value})
            except Exception:
                self._message('Could not update the search settings. Check the values and try again.')
                debug_traceback(self.debug)

    def _inspection_selection(self, change=None):
        parent = self.parent_ids.get(self.parent.value)
        if parent is None and self.parent.value in self.parent_ids.values():
            parent = self.parent.value
        valid_source = self.source.value in self.source.options and self._parents_source == self.source.value
        if self.planned_link.value is not None and parent is not None and self.planned_link.value != (self.source.value, parent):
            self.planned_link.value = None
        self.inspector.edges['Candidates'] = ([{'src': self.source.value, 'dst': parent}]
            if valid_source and parent else [])
        self.inspector._filter()
        self.inspector.link.value = (self.source.value, parent) if self.inspector.link.options else None
        if not self.source.value:
            message = 'No link selected. Choose a planned link, or select a Node and then a Parent.'
        elif self.source.value not in self.source.options:
            message = 'Node not accepted. Enter or select a complete eligible interface ID (including :d0:i0 where applicable).'
        elif not valid_source:
            message = 'No pair confirmed. Eligible parents have not been loaded for this node; use Refresh / recover.'
        elif not self.parent_ids:
            message = 'No eligible upstream interfaces are available for this node.'
        elif not self.parent.value:
            message = 'Node selected. Choose a Parent to confirm the link; no parent is selected automatically.'
        elif not parent:
            message = 'Parent not accepted. Select a suggested parent or enter its complete interface ID.'
        else:
            message = f'Confirmed pair: {self.source.value} → {parent}. Inspect or Propose uses this pair.'
        self.selection_status.value = '<p>' + escape(message) + '</p>'
        if not self.proposal_id:
            self.proposal_view.selected_index = None
        self._sync_selection_graph((self.source.value, parent) if valid_source and parent else None)
        self._buttons()

    def _sync_selection_graph(self, pair):
        """Render delivered topology with a presentation-only selected pair."""
        if pair == self._displayed_pair:
            return
        self._displayed_pair = None
        if pair is None:
            self.network_view.value = '<p>Select a confirmed Node–Parent pair to highlight it in the network.</p>'
            return
        if self._network_report is None:
            self.network_view.value = '<p>No delivered network is available to display this pair.</p>'
            return
        try:
            view = VisNetworkView(self._network_report, title='Selected link in the accepted network', focus_pair=pair)
            self.network_view.value = view._repr_html_()
            self._displayed_pair = pair
        except ValueError:
            self.network_view.value = '<p>The selected endpoints are missing from the saved graph. Refresh the network.</p>'

    def _source_changed(self, change):
        # A source change never silently carries over or chooses a parent.
        self.parent.value = ''
        if self.planned_link.value is not None and self.planned_link.value[0] != change['new']:
            self.planned_link.value = None
        if change['new'] not in self.source.options:
            self._parents_source = None
            self.parent_ids = {}
            self.parent.options = ()
            self.parent.value = ''
            self._inspection_selection()
            return
        try:
            rows = self._checked(self.project.mesh.path_options(change['new']))
            planned = self._saved_planned.get(change['new'], {})
            preferred = planned.get('parent')
            secondary = planned.get('alternate_parents', [])
            def distance(row):
                source = self._saved_nodes.get(change['new'], {})
                target = self._saved_nodes.get(row['node_id'], {})
                coords = [source.get('x'), source.get('y'), target.get('x'), target.get('y')]
                if all(isinstance(v, (int, float)) and isfinite(v) for v in coords):
                    return hypot(coords[0]-coords[2], coords[1]-coords[3])
                return float('inf')
            rows = sorted(rows, key=lambda row: (distance(row), row['node_id']))
            self.parent_ids = {}
            for row in rows:
                d = distance(row)
                label = f"{row['node_id']} — {d:,.0f} m" if isfinite(d) else f"{row['node_id']} — distance unavailable"
                if row['node_id'] == preferred:
                    label += ' — preferred parent'
                elif row['node_id'] in secondary:
                    label += ' — secondary parent'
                rank = row.get('rank')
                if isinstance(rank, (int, float)) and isfinite(rank):
                    label += f' (rank {rank:.3f})'
                self.parent_ids[label] = row['node_id']
            self._parents_source = change['new']
            self.parent.options = tuple(self.parent_ids)
            self.parent.value = ''
            self._message('Choose a parent, review search settings, then Propose. Parent rank is guidance, not a prediction.')
            self._buttons()
            self._inspection_selection()
        except Exception as exc:
            self._parents_source = None
            self.parent_ids = {}
            self.parent.options = ()
            self.parent.value = ''
            self._message(error_message(exc, 'Could not load eligible parents. Use Refresh / recover and try again.'))
            debug_traceback(self.debug)
            self._inspection_selection()

    def select(self, node_id, parent_id=None):
        """Select the same source/parent choices offered by the widgets."""
        if self.proposal_id or self.pending_operation:
            raise ValueError('Resolve or recover the current proposal before changing selection')
        if node_id not in self.source.options:
            raise ValueError('Select an eligible source interface')
        self.source.value = node_id
        if parent_id is not None:
            label = next((label for label, iid in self.parent_ids.items() if iid == parent_id), None)
            if label is None:
                raise ValueError('Select an eligible parent')
            self.parent.value = label
        return self

    def _planned_link_changed(self, change):
        if change['new'] is None:
            return
        try:
            self.select(*change['new'])
        except ValueError as exc:
            self.parent.value = ''
            self._inspection_selection()
            self._message(str(exc))

    def _load_planned_links(self):
        """Read delivered accepted topology; never infer links from candidates."""
        path = self.project.path / 'outputs/mesh_preparation.json'
        if not path.is_file():
            self._saved_nodes, self._saved_planned = {}, {}
            self._network_report = None
            self.planned_link.options = [('No saved planned links available', None)]
            return
        report = json.loads(path.read_text(encoding='utf-8'))
        self._network_report = report
        self._displayed_pair = None
        network = report.get('mesh_network', {}).get('latest_network', report)
        self._saved_nodes = {row['node_id']: row for row in network.get('rpl_nodes', [])}
        self._saved_planned = {row['node_id']: row for row in network.get('planned_nodes', [])}
        options = [('Choose an existing planned link…', None)]
        for node_id, row in sorted(self._saved_planned.items()):
            if node_id not in self.source.options:
                continue
            if row.get('parent') is not None:
                options.append((f"{node_id} → {row['parent']} — preferred", (node_id, row['parent'])))
            for parent in row.get('alternate_parents', []):
                if parent != row.get('parent'):
                    options.append((f'{node_id} → {parent} — secondary', (node_id, parent)))
        self.planned_link.value = None
        self.planned_link.options = options

    def refresh(self):
        """Read current eligibility and pending decision; never run planning."""
        decision = self._checked(self.project.mesh.get_proposal())
        state = decision.get('state', decision.get('proposal_state'))
        self.proposal_id = decision.get('proposal_id') if state == 'awaiting_decision' else None
        if self.proposal_id:
            self._show_proposal(decision)
        else:
            # Refresh may preserve a pair the user explicitly selected; this is
            # distinct from choosing a default parent for a newly selected node.
            selected_parent = self.parent_ids.get(self.parent.value)
            if selected_parent is None and self.parent.value in self.parent_ids.values():
                selected_parent = self.parent.value
            self.source.options = tuple(self._checked(self.project.mesh.path_options()))
            self._load_planned_links()
            self._message('Ready. Select a node and parent. No search has been started.')
            if self.source.value in self.source.options:
                self._source_changed({'new': self.source.value})
                if selected_parent is not None:
                    label = next((label for label, parent in self.parent_ids.items()
                                  if parent == selected_parent), None)
                    if label is not None:
                        self.parent.value = label
            if state == 'unavailable':
                self._show_proposal(decision, applicable=False)
            self._inspection_selection()
        self._buttons()
        return decision

    def _show_proposal(self, decision, *, applicable=True):
        pointer_path = self.project.path / 'outputs/mesh/proposal.json'
        pointer = json.loads(pointer_path.read_text(encoding='utf-8'))
        # Use only the SDK-verified delivered descriptor, never an arbitrary path.
        descriptor = next(item for item in decision['artifacts'] if item['role'] == 'mesh_proposal'
                          and item['path'] == pointer['artifact'])
        document = json.loads((self.project.path / descriptor['path']).read_text(encoding='utf-8'))
        pair_label = f"{document['node_id']} → {document['parent_id']}"
        self.proposal_view.set_title(0,
            ('Pending proposal: ' if applicable else 'Previous unsuccessful search: ') + pair_label)
        self.proposal_view.selected_index = 0 if applicable else None
        link = document['step']['attempts'][0]['result']
        latest = json.loads((self.project.path / 'outputs/mesh_preparation.json').read_text(encoding='utf-8'))
        self.last_view = VisNetworkView(link, title=('Proposed connection — not applied' if applicable else
                                                   'Best returned path — exceeds acceptance limit'),
                                       attached_equipment=latest.get('attached_equipment', []))
        self.last_view.save_html(self.project.path / 'views/proposed_link.html')
        self.link_view.value = self.last_view._repr_html_()
        search = link['mesh_search']
        worst = max((edge['metric'] for edge in link['planned_edges']), default=None)
        if not applicable:
            self._message(f"No acceptable proposal. Showing the best path returned by this search: "
                          f"path cost {search['path_cost']:.3f}; worst segment {worst}; "
                          f"quality target {search['segment_threshold']}; hard limit {search.get('hard_limit')}. "
                          'The accepted network is unchanged. Adjust the search settings or hard limit and Propose again. '
                          'Apply is disabled for this result.')
            return
        quality = ('Quality target met. ' if search['meets_segment_threshold'] else
                   'Quality target unmet; fallback is within the explicit hard limit. ')
        self._message(f"Proposal {document['node_id']} → {document['parent_id']}: "
                      f"{len(search['repeaters'])} repeaters; path cost {search['path_cost']:.3f}. "
                      + quality + 'The accepted network is unchanged. Apply or Discard before continuing.')

    def propose(self):
        if self.proposal_id or self.pending_operation:
            raise ValueError('Apply/discard or recover before proposing again')
        if not self.inspector.link.value:
            raise ValueError('Choose a valid node and eligible parent')
        self.link_view.value = ''
        self.last_view = None
        self._message('Searching on the server. The accepted network remains unchanged; please wait.')
        report = self._checked(self.project.mesh.propose_link(*self.inspector.link.value,
            wait=False, geo_base_url=self.geo_base_url, geo_timeout=self.geo_timeout, **deepcopy(self.config)))
        self.pending_operation = report.get('operation_id') if report.get('state') == 'running' else None
        self._buttons()
        return self.recover() if self.pending_operation else report

    def recover(self):
        """Complete delivery using the existing operation ID; never repeat search."""
        if self.pending_operation:
            report = self.project.mesh.wait_operation(self.pending_operation,
                on_progress=lambda values: self._message('Searching on the server: ' + (values.get('stage') or 'working') + '…'))
            self.last_report = report
            self.pending_operation = None
            if report.get('valid') is False:
                self.refresh()
                self.link_view.value = ''
                self.last_view = None
                message = 'The server search failed. Review the search settings before starting another proposal.'
                if self.config['hard_limit'] is not None and self.config['hard_limit'] < self.config['segment_threshold']:
                    message += ' Set the hard limit to at least the quality target.'
                if self.debug or debug_enabled():
                    print(report.get('issues', []))
                self._message(message)
                return report
            if 'can_apply' in report and not report['can_apply']:
                self.refresh()
                return report
        decision = self.refresh()
        if decision.get('state') == 'applied':
            self.show_network()
        return decision

    def apply(self):
        if not self.proposal_id:
            raise ValueError('No proposal awaits a decision')
        self._message('Applying the saved proposal and saving delivered files locally…')
        report = self._checked(self.project.mesh.apply_proposal(self.proposal_id))
        self.last_report = report
        self.proposal_id = None
        self.link_view.value = ''
        self.refresh()
        self.show_network()
        self._message('Applied. Updated planning files are saved locally; the network below shows the latest accepted state.')
        return report

    def discard(self):
        if not self.proposal_id:
            raise ValueError('No proposal awaits a decision')
        report = self._checked(self.project.mesh.discard_proposal(self.proposal_id))
        self.last_report = report
        self.proposal_id = None
        self.link_view.value = ''
        self.refresh()
        self._message('Discarded. The accepted network is unchanged. You can create another proposal.')
        return report

    def show_network(self):
        path = self.project.path / 'outputs/mesh_preparation.json'
        self._network_report = json.loads(path.read_text(encoding='utf-8'))
        pair = self.inspector.link.value
        view = VisNetworkView(self._network_report, title='Latest accepted network', focus_pair=pair)
        self._displayed_pair = pair
        view.save_html(self.project.path / 'views/current_network.html')
        self.network_view.value = view._repr_html_()
        return view


# Preserve existing notebooks and integrations.
LinkReplanningControl = LinkInspectionAndReplanningControl
