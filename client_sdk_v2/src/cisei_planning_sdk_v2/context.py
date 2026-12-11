"""Shared connection defaults, captured by each newly created planning client."""
from dataclasses import dataclass, field, replace
from math import isfinite
import os
from urllib.parse import urlsplit


@dataclass(frozen=True)
class SDKContext:
    network_url: str = field(default_factory=lambda: os.getenv('NETWORK_SERVICE_URL', 'http://network-service:8080'))
    features_url: str = field(default_factory=lambda: os.getenv('PLANNING_FEATURES_BASE_URL') or os.getenv('FEATURES_SERVICE_URL') or os.getenv('GEO_BASE_URL') or 'http://features:8080')
    network_timeout: float = 120.0
    features_timeout: float = 120.0
    debug: bool = False

    def __post_init__(self):
        if not isinstance(self.debug, bool):
            raise ValueError("debug must be a boolean")
        for name in ('network_url', 'features_url'):
            value = getattr(self, name)
            parsed = urlsplit(value)
            if parsed.scheme not in ('http', 'https') or not parsed.netloc or parsed.query or parsed.fragment:
                raise ValueError(f'{name} must be an HTTP(S) base URL without query or fragment')
            object.__setattr__(self, name, value.rstrip('/'))
        for name in ('network_timeout', 'features_timeout'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value <= 0:
                raise ValueError(f'{name} must be a positive finite number of seconds')


_context = None


def get_context():
    """Return the notebook/process default context (no connections are opened)."""
    global _context
    if _context is None:
        _context = SDKContext()
    return _context


def configure_context(**settings):
    """Update defaults for subsequently created clients and notebook controls."""
    global _context
    _context = replace(get_context(), **settings)
    return _context


def context_for(project):
    return getattr(getattr(project, '_client', None), 'context', None) or get_context()


# Local viewer selection is separate from immutable service configuration.
_current_project = None


def get_current_project():
    """Return the most recently opened project in this process."""
    project = _current_project
    if project is None:
        raise ValueError('No default project is open. Open a project or pass a Project, folder or artifact explicitly.')
    return project


def _set_current_project(project):
    global _current_project
    _current_project = project


def _clear_current_project(project):
    global _current_project
    if _current_project is project:
        _current_project = None
