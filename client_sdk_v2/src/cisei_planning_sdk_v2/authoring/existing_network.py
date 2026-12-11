"""Read resolved network configuration and optional topology without planning.

The stored dictionaries keep the existing scenario/result vocabulary. Tables
are copies of their actual entity records, not reconstructed CSV instances.
"""
from copy import deepcopy
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from collections.abc import Mapping

import tomlkit

from .errors import ReplacementSetError


def _check(condition, message):
    if not condition:
        raise ReplacementSetError(message)


def _read(path):
    path = Path(path).expanduser().absolute()
    _check(path.resolve() == path and path.is_file(), 'Network input must be a regular non-symlink file.')
    data = path.read_bytes()
    return (tomlkit.parse(data.decode('utf-8')).unwrap() if path.suffix == '.toml'
            else json.loads(data)), sha256(data).hexdigest()


class ExistingNetwork:
    """Defensive snapshot of canonical configuration and optional evidence."""
    def __init__(self, scenario, result=None, *, source_path=None, source_file=None,
                 source_is_folder=False, fingerprints=None):
        _check(isinstance(scenario, Mapping) and isinstance(scenario.get('sites'), list)
               and scenario['sites'], 'A resolved scenario with embedded sites is required; compile CSV sources first.')
        self._scenario = deepcopy(dict(scenario))
        self._result = deepcopy(dict(result)) if isinstance(result, Mapping) else None
        _check(result is None or isinstance(result, Mapping), 'Existing topology must be a result object when provided.')
        self.source_path = source_path
        self.source_file = source_file
        self.source_is_folder = source_is_folder
        self.fingerprints = deepcopy(fingerprints or {})
        for name in ('devices', 'interfaces', 'antennas', 'net'):
            _check(isinstance(self._scenario.get(name, {}), dict), f'Resolved {name} must be a table.')
        _check(isinstance(self._scenario.get('net', {}).get('candidate_edges', []), list), 'Declared candidate_edges must be an array.')
        sites, devices, interfaces = {}, {}, {}
        for site in self._scenario['sites']:
            _check(isinstance(site, dict) and isinstance(site.get('site_id'), str)
                   and site['site_id'] and site['site_id'] not in sites, 'Resolved sites require unique site_id values.')
            sid = site['site_id']; sites[sid] = site
            _check(isinstance(site.get('devices'), list) and isinstance(site.get('interfaces'), list),
                   'Each resolved site must contain devices and interfaces arrays.')
            local_devices = set()
            for device in site['devices']:
                _check(isinstance(device, dict) and isinstance(device.get('device_id'), str)
                       and device['device_id'] and device['device_id'] not in devices,
                       'Resolved equipment requires unique device_id values.')
                _check(device.get('site_id', sid) == sid, 'Device site ownership is inconsistent.')
                did = device['device_id']; local_devices.add(did)
                devices[did] = {**device, 'site_id': sid}
            for interface in site['interfaces']:
                _check(isinstance(interface, dict) and isinstance(interface.get('interface_id'), str)
                       and interface['interface_id'] and interface['interface_id'] not in interfaces,
                       'Resolved interfaces require unique interface_id values.')
                _check(interface.get('device_id') in local_devices and interface.get('site_id', sid) == sid,
                       'Interface device/site ownership is inconsistent.')
                interfaces[interface['interface_id']] = {**interface, 'site_id': sid}
        self._sites, self._devices, self._interfaces = sites, devices, interfaces
        for edge in self._scenario.get('net', {}).get('candidate_edges', []):
            self._edge(edge)
        if self._result is not None:
            for name in ('rpl_nodes', 'interface_inventory', 'planned_nodes'):
                records = self._result.get(name, [])
                _check(isinstance(records, list), f'{name} must be an array.')
                seen = set()
                for node in records:
                    _check(isinstance(node, dict) and isinstance(node.get('node_id'), str) and node['node_id'] in interfaces
                           and node['node_id'] not in seen, f'{name} references a duplicate/unknown interface.')
                    iid = node['node_id']; seen.add(iid); interface = interfaces[iid]
                    _check(node.get('device_id', interface['device_id']) == interface['device_id']
                           and node.get('site_id', interface['site_id']) == interface['site_id'],
                           'Saved topology ownership disagrees with resolved configuration.')
                    value = node.get('rank')
                    _check(value is None or isinstance(value, (int, float)) and not isinstance(value, bool)
                           and isfinite(value) and value >= 0, 'Saved calculated rank must be finite or null.')
                    parent = node.get('parent')
                    _check(parent is None or isinstance(parent, str) and parent in interfaces and parent != iid, 'Saved preferred parent references an invalid interface.')
            for name in ('planned_edges', 'metric_edges', 'candidate_edges'):
                _check(isinstance(self._result.get(name, []), list), f'{name} must be an array.')
                for edge in self._result.get(name, []):
                    self._edge(edge)
            built = self._scenario.get('build_report', {}).get('inputs')
            solved = self._result.get('project_run', {}).get('inputs')
            _check(not built or not solved or built == solved, 'Existing result belongs to another input compilation.')

    def _edge(self, edge):
        _check(isinstance(edge, dict) and isinstance(edge.get('src'), str) and isinstance(edge.get('dst'), str)
               and edge['src'] in self._interfaces and edge['dst'] in self._interfaces and edge['src'] != edge['dst'],
               'Existing link references an unknown or identical interface.')
        metric = edge.get('metric')
        _check(metric is None or isinstance(metric, (int, float)) and not isinstance(metric, bool)
               and isfinite(metric) and metric >= 0, 'Existing link metric must be finite and nonnegative when present.')

    @property
    def scenario(self):
        return deepcopy(self._scenario)

    @property
    def result(self):
        return deepcopy(self._result)

    def tables(self):
        """Expose real instance and topology records; profile catalogs stay in scenario."""
        result = self._result or {}
        return deepcopy({'sites': list(self._sites.values()), 'devices': list(self._devices.values()),
                         'interfaces': list(self._interfaces.values()),
                         **{name: result.get(name, []) for name in
                            ('rpl_nodes', 'interface_inventory', 'planned_nodes', 'planned_edges', 'metric_edges')},
                         'candidate_edges': self._scenario.get('net', {}).get('candidate_edges', [])})


def read_existing_network(source, *, result=None):
    """Read a resolved dictionary, {scenario,result} bundle, JSON file or folder.

    A folder uses compiled_scenario.json when present, otherwise an embedded
    scenario.toml. No CSV expansion, compilation, rank calculation or solve is
    performed. result.json is optional and never needed just to select IDs.
    """
    fingerprints = {}; folder = None; source_file = None; source_is_folder = False
    if isinstance(source, ExistingNetwork):
        return ExistingNetwork(source.scenario, source.result if result is None else result,
                               source_path=source.source_path, source_file=source.source_file,
                               source_is_folder=source.source_is_folder, fingerprints=source.fingerprints)
    if isinstance(source, Mapping):
        document = deepcopy(dict(source))
    else:
        path = Path(getattr(source, 'path', source)).expanduser().absolute()
        _check(path.resolve() == path, 'Network source must not follow a symlink.')
        folder = path if path.is_dir() else path.parent
        source_is_folder = path.is_dir()
        if path.is_dir():
            path = path / ('compiled_scenario.json' if (path / 'compiled_scenario.json').exists() else 'scenario.toml')
        document, fingerprints['configuration_sha256'] = _read(path)
        source_file = path
    _check(isinstance(document, dict), 'Network configuration must be an object.')
    wrapped = 'sites' not in document and isinstance(document.get('scenario'), dict) and 'sites' in document['scenario']
    scenario = document['scenario'] if wrapped else document
    evidence = result if result is not None else document.get('result') if wrapped else None
    if evidence is None and not (wrapped and 'result' in document) and folder is not None and (folder / 'result.json').exists():
        evidence = folder / 'result.json'
    if isinstance(evidence, (str, Path)):
        evidence, fingerprints['result_sha256'] = _read(evidence)
    return ExistingNetwork(scenario, evidence, source_path=folder, source_file=source_file,
                           source_is_folder=source_is_folder, fingerprints=fingerprints)
