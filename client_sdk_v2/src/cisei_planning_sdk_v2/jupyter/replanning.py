"""Manual source/parent selection over public SDK calls and delivered artifacts.

The server owns eligibility, parameter validation, search and application.
This control keeps next-request configuration and renders a single saved link
proposal. Apply/Discard never launch another search. HTML remains read-only.
"""
from copy import deepcopy
from html import escape
import json
import os
from pathlib import Path
from uuid import uuid4

import ipywidgets as widgets
from IPython.display import display

from ..ui import VisNetworkView
from ..errors import SavedArtifactsUnavailable
from ..output_delivery import _destination
from .feedback import debug_enabled, debug_traceback, error_message, install_notebook_feedback


def _example_client(project_name, workspace, network_url, timeout=120):
    from .. import PlanningClient
    install_notebook_feedback()
    if workspace is None:
        configured = os.environ.get('CISEI_EXAMPLES_WORKSPACE')
        locations = [Path(configured)] if configured else [Path.cwd(), Path.cwd().parent, Path.cwd() / 'examples_v2']
        workspace = next((path.resolve() for path in locations if (path / 'projects' / project_name).is_dir()), None)
        if workspace is None:
            raise FileNotFoundError('Example workspace not found. Pass workspace=your_examples_folder.')
    client = PlanningClient(network_url or os.environ.get('NETWORK_SERVICE_URL', 'http://network-service:8080'),
                            workspace=workspace, timeout=timeout)
    return client, client.workspace / 'projects' / project_name


def open_example(project_name, *, workspace=None, network_url=None):
    """Locate a prepared Mesh example and open its saved state."""
    client, folder = _example_client(project_name, workspace, network_url)
    return open_saved_project(client, folder)


def open_source_example(project_name, *, workspace=None, network_url=None, timeout=120, features_from=None):
    """Open a source example, validate/compile inputs and activate; timeout is HTTP seconds."""
    client, folder = _example_client(project_name, workspace, network_url, timeout=timeout)
    project = _open_local_project(client, folder)
    print('Synchronizing and validating the project inputs…', flush=True)
    LinkReplanningControl._checked(project.sync())
    LinkReplanningControl._checked(project.validate())
    _restore_or_build_source_project(project, folder, features_from=features_from)
    print('Ready. The project inputs are loaded.', flush=True)
    return project


def _restore_or_build_source_project(project, folder, *, features_from=None):
    """Recover disposable saved outputs while retaining authoritative inputs."""
    operations = project.status(include_runtime=False)['operations']
    recoverable = {'no_saved_artifacts', 'saved_artifact_missing',
                   'incomplete_saved_checkpoint', 'invalid_saved_checkpoint',
                   'invalid_saved_artifact', 'invalid_saved_compilation'}
    if operations['restore']['ready']:
        saved = any((folder / name).is_file() for name in (
            'outputs/planning/checkpoint.json', 'restore-inventory.json',
            'compiled_scenario.json', 'outputs/features/index.json'))
        try:
            report = (project.restore() if saved else
                      project.restore_features_from(features_from) if features_from is not None else None)
            if report is not None:
                issues = report.get('issues', [])
                if report.get('valid') is False and issues and all(
                        item.get('code') in recoverable for item in issues):
                    print('Saved outputs are incomplete. Rebuilding from project inputs…', flush=True)
                else:
                    LinkReplanningControl._checked(report)
        except (SavedArtifactsUnavailable, FileNotFoundError):
            print('Saved outputs are missing. Rebuilding from project inputs…', flush=True)
        operations = project.status(include_runtime=False)['operations']
    if not operations['activate']['ready']:
        _backup_generated_outputs(folder)
        LinkReplanningControl._checked(project.build())
    LinkReplanningControl._checked(project.activate())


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
    """Resume a saved Mesh project or restore the latest locally saved state."""
    folder = Path(folder)
    project = _open_local_project(client, folder)
    status = project.status(include_runtime=False)
    if status.get('pending_proposal', {}).get('state') == 'awaiting_decision':
        print('Recovering pending proposal. Decide first; local input edits are not synchronized yet.', flush=True)
        project.mesh.get_proposal()
    else:
        print('Synchronizing declared inputs…', flush=True)
        LinkReplanningControl._checked(project.sync())
    if project.status(include_runtime=False)['operations']['restore']['ready']:
        print('Restoring saved network and features; no planning is running…', flush=True)
        archive = None if (folder / 'outputs/planning/checkpoint.json').exists() else folder / 'migration.zip'
        report = LinkReplanningControl._checked(project.restore(archive=archive))
        if not all(report['restored'][key] for key in ('compiled', 'features', 'planning')):
            raise ValueError('Saved project was not fully restored; inspect the restoration report')
    print('Activating the saved planning state…', flush=True)
    LinkReplanningControl._checked(project.activate())
    report = json.loads((folder / 'outputs/mesh_preparation.json').read_text(encoding='utf-8'))
    network = report['mesh_network']
    latest = network.get('latest_network', report)
    quality = network['quality']
    print(f"Ready: {len(latest['planned_nodes'])} interfaces, {len(latest['planned_edges'])} links; "
          f"{len(quality['disconnected'])} disconnected; {len(quality['segments_above_target'])} links above target.")
    return project


class LinkReplanningControl:
    def __init__(self, project, *, geo_base_url=None, debug=False, **config):
        self.project, self.geo_base_url, self.debug = project, geo_base_url, debug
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
        self.source = widgets.Combobox(description='Node', ensure_option=True, continuous_update=False,
                                       layout=widgets.Layout(width='95%'))
        self.parent = widgets.Combobox(description='Parent', ensure_option=True, continuous_update=False,
                                       layout=widgets.Layout(width='95%'))
        self.parent_ids = {}
        self.status = widgets.HTML()
        self.budget = widgets.HTML()
        self.summary = widgets.HTML()
        self.link_view = widgets.HTML()
        self.network_view = widgets.HTML()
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
        self.widget = widgets.VBox([self.source, self.parent, widgets.HBox(list(self.controls.values())[:3]),
            widgets.HBox(list(self.controls.values())[3:]), self.budget, details,
            widgets.HBox(list(self.buttons.values())), self.status, self.link_view, self.network_view])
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
        self.buttons['Propose'].disabled = locked or not self.parent.value
        self.buttons['Apply'].disabled = self.busy or self.proposal_id is None
        self.buttons['Discard'].disabled = self.busy or self.proposal_id is None
        self.buttons['Refresh / recover'].disabled = self.busy
        self.buttons['Show current network'].disabled = self.busy
        self.source.disabled = self.parent.disabled = locked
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

    def _source_changed(self, change):
        if change['new'] not in self.source.options:
            return
        try:
            rows = self._checked(self.project.mesh.path_options(change['new']))
            self.parent_ids = {f"{row['node_id']} (rank {row['rank']:.3f})": row['node_id'] for row in rows}
            previous = self.parent.value
            self.parent.options = tuple(self.parent_ids)
            self.parent.value = previous if previous in self.parent_ids else (self.parent.options[0] if self.parent.options else '')
            self._message('Choose a parent, review search settings, then Propose. Parent rank is guidance, not a prediction.')
            self._buttons()
        except Exception as exc:
            self.parent_ids = {}
            self.parent.options = ()
            self.parent.value = ''
            self._message(error_message(exc, 'Could not load eligible parents. Use Refresh / recover and try again.'))
            debug_traceback(self.debug)
            self._buttons()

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

    def refresh(self):
        """Read current eligibility and pending decision; never run planning."""
        decision = self._checked(self.project.mesh.get_proposal())
        state = decision.get('state', decision.get('proposal_state'))
        self.proposal_id = decision.get('proposal_id') if state == 'awaiting_decision' else None
        if self.proposal_id:
            self._show_proposal(decision)
        else:
            self.source.options = tuple(self._checked(self.project.mesh.path_options()))
            self._message('Ready. Select a node and parent. No search has been started.')
            if self.source.value in self.source.options:
                self._source_changed({'new': self.source.value})
            if state == 'unavailable':
                self._show_proposal(decision, applicable=False)
        self._buttons()
        return decision

    def _show_proposal(self, decision, *, applicable=True):
        pointer_path = self.project.path / 'outputs/mesh/proposal.json'
        pointer = json.loads(pointer_path.read_text(encoding='utf-8'))
        # Use only the SDK-verified delivered descriptor, never an arbitrary path.
        descriptor = next(item for item in decision['artifacts'] if item['role'] == 'mesh_proposal'
                          and item['path'] == pointer['artifact'])
        document = json.loads((self.project.path / descriptor['path']).read_text(encoding='utf-8'))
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
        if self.source.value not in self.source.options or self.parent.value not in self.parent_ids:
            raise ValueError('Choose a valid node and eligible parent')
        self.link_view.value = ''
        self.last_view = None
        self._message('Searching on the server. The accepted network remains unchanged; please wait.')
        report = self._checked(self.project.mesh.propose_link(self.source.value, self.parent_ids[self.parent.value],
            wait=False, geo_base_url=self.geo_base_url, **deepcopy(self.config)))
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
        view = VisNetworkView.from_project(self.project.path, title='Latest accepted network')
        view.save_html(self.project.path / 'views/current_network.html')
        self.network_view.value = view._repr_html_()
        return view
