"""Shared read-only Mesh construction summary with the accepted-network viewer."""
from html import escape
from .vis_network import VisNetworkView
from .viewers import _read


class MeshExpansionView(VisNetworkView):
    """Expose saved construction steps, not an iteration selector or planner."""
    def __init__(self, source=None, **kwargs):
        from .project_sources import resolve_source
        source = resolve_source(source, artifact='outputs/mesh_preparation.json')
        self._report = _read(source)
        self._mesh = self._report.get('mesh_network', {})
        if not self._mesh:
            raise ValueError('A saved Mesh expansion report is required')
        super().__init__(self._report, **kwargs)

    def to_html(self):
        mesh = self._mesh
        steps = mesh.get('steps', [])
        pending = mesh.get('expansion_pending', mesh.get('unserved_interfaces'))
        pending_text = ', '.join(map(str, pending)) if pending else 'None' if pending == [] else 'Not reported'
        overview = ''
        if isinstance(pending, list):
            failed = set(mesh.get('expansion_tried', [])) & set(pending)
            required = mesh.get('required_interfaces')
            connected = str(len(set(required) - set(pending))) if isinstance(required, list) else 'Not reported'
            overview = f'<p><strong>Connected required interfaces:</strong> {connected} · <strong>Remaining:</strong> {len(pending)}</p>'
            for label, nodes in (('Failed studies — no accepted path since the latest reset', sorted(failed)),
                                 ('Awaiting study — eligible now', sorted(set(pending) - failed))):
                overview += '<p><strong>' + label + ':</strong> ' + str(len(nodes)) + '</p>'
                if nodes:
                    overview += '<div style="max-height: 180px; overflow: auto;"><ul>'
                    for node in nodes:
                        history = [s for s in steps if s.get('source') == node]
                        note = (f'{len(history)} recorded studies; latest step {history[-1].get("step")}'
                                if history else 'Never studied')
                        if node not in failed and history:
                            note += '; eligible again after reset'
                        overview += '<li>' + escape(str(node)) + ' — ' + escape(note) + '</li>'
                    overview += '</ul></div>'
            status = mesh.get('expansion_status')
            if status == 'stalled':
                overview += '<p><strong>Stalled:</strong> required interfaces remain, but no eligible studies remain under the current search configuration and configured retry profiles. Review failed paths, change search settings or consider additional infrastructure; repeating unchanged settings preserves the failed-node list.</p>'
            elif status == 'paused':
                overview += '<p><strong>Paused:</strong> the round budget was reached. Continue construction to study eligible remaining interfaces; failed interfaces become eligible again after a successful connection or a search-setting change.</p>'
            elif not pending:
                overview += '<p>All required interfaces are connected in the construction state. Continue with final candidate generation, metrics and solving.</p>'
        summary = ('<section class="records"><h2>Repeater construction</h2><p>Status: '
                   + escape(str(mesh.get('expansion_status', mesh.get('phase', 'unknown'))))
                   + f' · {len(steps)} construction steps · {len(mesh.get("selected_repeaters", []))} selected repeaters'
                   + '</p>' + overview
                   + ('<p>Pending required interfaces: ' + escape(pending_text) + '</p>' if pending is None else '')
                   + '<details><summary>Construction steps and repeaters</summary>'
                   + '<div style="max-height: 320px; overflow: auto;" tabindex="0" '
                   + 'role="region" aria-label="Mesh construction steps">'
                   + '<table><thead><tr><th>Step</th><th>Required interface</th><th>Selected parent</th>'
                   + '<th>Parent trials</th><th>Outcome</th></tr></thead><tbody>')
        for step in steps:
            destination = step.get('selected_destination')
            values = (step.get('step'), step.get('source'), destination or 'None',
                      len(step.get('attempts', [])), 'Applied' if step.get('applied_iteration') is not None else 'No accepted path')
            summary += '<tr>' + ''.join('<td>' + escape(str(v)) + '</td>' for v in values) + '</tr>'
        summary += '</tbody></table></div><p>A construction step studies one required interface; it may add several repeaters. '
        summary += '</p></details><p>'
        summary += 'The diagram shows the latest accepted construction state, not the final graph solve.</p></section>'
        return super().to_html().replace('</header>', '</header>' + summary, 1)
