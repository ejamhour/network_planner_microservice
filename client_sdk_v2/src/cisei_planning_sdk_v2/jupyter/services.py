"""Notebook rendering for the shared read-only service check."""
from html import escape
from IPython.display import HTML
from ..services import service_status


def show_service_status(**options):
    report = service_status(**options)
    rows = ''.join('<tr><td>' + escape(row['service'].title()) + '</td><td>'
        + escape(row['url']) + '</td><td>' + ('Available' if row['available'] else 'Unavailable')
        + '</td><td>' + escape(row['message']) + '</td></tr>' for row in report['services'])
    return HTML('<table><thead><tr><th>Service</th><th>Endpoint</th><th>Status</th><th>Details</th>'
        '</tr></thead><tbody>' + rows + '</tbody></table><p>Read-only hub checks from this notebook. '
        'No sessions or workers started; registration and geographic calculations are not tested.</p>')
