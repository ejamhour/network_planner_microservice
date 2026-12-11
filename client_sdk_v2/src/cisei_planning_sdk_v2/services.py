"""Read-only hub probes; no registration, worker creation or project changes."""
from concurrent.futures import ThreadPoolExecutor
from math import isfinite
from time import monotonic
import requests
from .context import get_context


def service_status(*, context=None, network_url=None, features_url=None, timeout=5.0):
    """Probe both /status endpoints, using short independent request deadlines.

    Hub availability does not guarantee registration, worker readiness or
    Networking-to-Features reachability. This check runs from the caller.
    """
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not isfinite(timeout) or timeout <= 0:
        raise ValueError('Status timeout must be positive finite seconds')
    context = get_context() if context is None else context
    urls = {'networking': context.network_url if network_url is None else network_url,
            'features': context.features_url if features_url is None else features_url}
    def probe(item):
        name, url = item
        start = monotonic()
        row = {'service': name, 'url': url, 'available': False}
        try:
            response = requests.get(url.rstrip('/') + '/status', timeout=timeout, allow_redirects=False)
            row['http_status'] = response.status_code
            if response.status_code != 200:
                row['message'] = f'Status endpoint returned HTTP {response.status_code}.'
            else:
                payload = response.json()
                healthy = isinstance(payload, dict) and (str(payload.get('status', '')).lower() in ('ok', 'running', 'ready', 'healthy')
                    or (isinstance(payload.get('hub'), dict) and payload['hub'].get('running') is True))
                if healthy:
                    row.update(available=True, message='Hub reachable.')
                else:
                    row['message'] = 'Status endpoint did not report a healthy hub.'
        except requests.Timeout:
            row['message'] = f'Status request timed out after {timeout:g} seconds.'
        except requests.RequestException:
            row['message'] = 'Could not connect. Check the endpoint and service.'
        except ValueError:
            row['message'] = 'Status endpoint did not return valid JSON.'
        row['elapsed_seconds'] = round(monotonic() - start, 3)
        return row
    with ThreadPoolExecutor(max_workers=2) as executor:
        rows = list(executor.map(probe, urls.items()))
    return {'valid': all(row['available'] for row in rows), 'services': rows}
