"""Optional Mesh progress and batching through the ordinary SDK methods."""
from html import escape
import ipywidgets as widgets
from IPython.display import display
from .cell import _compute_metrics_batches


def add_mesh_repeaters(project, *, max_rounds=1, geo_base_url=None, **options):
    """Run a bounded Mesh batch with progress; no callbacks in notebook cells."""
    status = widgets.HTML('Starting Mesh construction…')
    display(status)
    def progress(report):
        fields = ('stage', 'connected', 'required', 'pending', 'repeaters', 'steps',
                  'source', 'destination', 'attempt', 'attempts', 'retry_profile')
        status.value = ' · '.join(escape(f'{key}: {report[key]}') for key in fields if report.get(key) is not None)
    try:
        report = project.mesh.add_repeaters(max_rounds=max_rounds, geo_base_url=geo_base_url,
                                           on_progress=progress, **options)
    except Exception:
        status.value = 'Construction did not return normally. Inspect the operation and recover saved outputs before retrying.'
        raise
    if report.get('valid') is False:
        message = '; '.join(item.get('message', item.get('code', 'Operation failed')) for item in report.get('issues', []))
        status.value = escape(message)
        raise ValueError(message)
    status.value = escape(f"Construction: {report.get('expansion_status', 'completed')} · "
                          f"{report.get('rounds_completed', 0)} studies in this call. Saved outputs delivered.")
    return report


def compute_mesh_metrics(project, *, geo_base_url=None, batch_size=10, batch_offset=0,
                         geo_timeout=None, feature_cache_name=None, feature_group='full', on_batch=None):
    """Compute/save Mesh batches; direction/symmetry follow Mesh server settings."""
    return _compute_metrics_batches(project.mesh, geo_base_url=geo_base_url, batch_size=batch_size,
        batch_offset=batch_offset, geo_timeout=geo_timeout, feature_cache_name=feature_cache_name,
        feature_group=feature_group, on_batch=on_batch)
