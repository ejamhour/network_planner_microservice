"""TOML and project IO for replacement sets; no planning or HTTP calls."""
from hashlib import sha256
from copy import deepcopy
import json
from math import inf, isfinite
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import tomlkit

from .assemblies import expand, Wiring
from .existing_network import read_existing_network
from .errors import ReplacementSetError
from .network_selection import select_network_groups
from .replacements import _input, _merge, _paths, _reapply_prepared, SECTIONS


def _check(condition, message):
    if not condition:
        raise ReplacementSetError(message)


def _toml_values(value):
    # Canonical compiled JSON uses null for unset/infinite defaults. TOML
    # represents these defaults by omission, not an invented numeric value.
    if isinstance(value, dict):
        return {k: _toml_values(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_toml_values(v) for v in value]
    return value


def _json_values(value):
    if isinstance(value, dict):
        return {k: _json_values(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_values(v) for v in value]
    return None if isinstance(value, float) and not isfinite(value) else value


def read_replacement_recipe(path):
    """Read the proposed set-based TOML shape without applying replacements."""
    path = Path(path).expanduser().absolute()
    _check(path.resolve() == path and path.is_file(), 'Recipe must be an existing non-symlink file.')
    document = tomlkit.parse(path.read_text(encoding='utf-8')).unwrap()
    _check(not set(document) - (SECTIONS | {'sets', 'views', 'assemblies'}), 'Unsupported recipe section.')
    for section in ('scenario', 'antennas', 'antenna_library', 'interfaces', 'devices', 'metrics', 'net'):
        _check(isinstance(document.get(section, {}), dict), f'Recipe {section} must be a table.')
    actions = document.get('replacement', [])
    _check(isinstance(actions, list) and all(isinstance(a, dict) for a in actions),
           'Use ordered [[replacement]] actions.')
    _check(isinstance(document.get('assemblies', {}), dict), 'assemblies must be a table.')
    _check(isinstance(document.get('sets', {}), dict) and
           (document.get('sets') or any('device_id' in action for action in actions)),
           'Use device_id or [sets.<name>] with read-only SELECT queries.')
    files = document.get('files', {})
    _check(isinstance(files, dict) and not set(files) - {'metrics'} and isinstance(files.get('metrics', {}), dict),
           'Recipe [files] supports only [files.metrics].')
    _check(not set(document.get('net', {})) - {'connectivity'}, 'Recipe topology/fixed-link imports are not supported.')
    return document


def _check_catalog(original, extension):
    for section in ('devices', 'interfaces', 'antennas'):
        for name, value in extension.get(section, {}).items():
            _check(name not in original.get(section, {}) or original[section][name] == value,
                   f'Define a new replacement profile instead of modifying {section}.{name}.')


def preview_replacements(source, *, recipe, result=None, max_query_steps=10_000_000):
    """Read-only preview of query groups and ordered actions; writes no files."""
    network = read_existing_network(source, result=result)
    document = read_replacement_recipe(recipe)
    original = network.scenario
    if 'assemblies' in document or any('link_assignment' in r for r in document.get('replacement', [])):
        _check_catalog(original, document)
    config = _merge(original, document)
    plan, _ = _resolve(network, config, max_query_steps, preview=True)
    return plan


def _resolve(network, config, max_query_steps=10_000_000, *, preview=False):
    actions = config.pop('replacement', [])
    assemblies = config.pop('assemblies', {})
    selectors = [{k: v for k, v in action.items() if k != 'link_assignment'} for action in actions]
    plan = select_network_groups(network, config.pop('sets', {}), views=config.pop('views', {}),
                                 replacements=selectors, profiles={**config.get('devices', {}), **assemblies},
                                 max_query_steps=max_query_steps)
    assignments = {a['id']: a for a in plan['assignments']}
    for action in assignments.values():
        rule = actions[action['replacement_index']]
        if 'link_assignment' in rule:
            action['link_assignment'] = rule['link_assignment']
    if preview and not assemblies and not any('link_assignment' in a for a in actions):
        return plan, []
    affected = _apply_assignments(config, assignments, network.result or {}, assemblies)
    return plan, affected


def _apply_assignments(config, assignments, topology, assemblies):
    groups = {}
    if assemblies or any('link_assignment' in a for a in assignments.values()):
        assignments, groups = expand(config, assignments, assemblies)
    original_interfaces = {i['interface_id']: i for s in config['sites'] for i in s['interfaces']}
    original_ids = set(original_interfaces)
    changed, kept, removed = set(), set(original_ids), set()
    for site in config['sites']:
        updated_interfaces = []
        for device in site['devices']:
            did = device['device_id']; owned = [i for i in site['interfaces'] if i['device_id'] == did]
            if did not in assignments:
                updated_interfaces.extend(owned); continue
            profile_id = assignments[did]['replace_with']; profile = config['devices'][profile_id]
            original_profile = config.get('devices', {}).get(device.get('device_profile'), {})
            equipment_fields = {'device_id', 'site_id', 'device_profile', 'connected', 'can_route', 'rank', 'mount_height_m'} | set(original_profile) | set(profile)
            metadata = {key: deepcopy(value) for key, value in device.items() if key not in equipment_fields}
            _check(isinstance(profile.get('interfaces'), list) and profile['interfaces'], 'Replacement profile requires interfaces.')
            changed.update(i['interface_id'] for i in owned)
            available = list(owned)
            new_interfaces = []
            for index, name in enumerate(profile['interfaces']):
                radio = config.get('interfaces', {}).get(name)
                _check(isinstance(radio, dict) and (radio.get('medium') == 'external'
                       or radio.get('antenna_id') in config.get('antennas', {})), 'Replacement radio/antenna is unknown.')
                matching = next((i for i in available if i.get('interface_profile') == name), None)
                if matching:
                    iid = matching['interface_id']; available.remove(matching)
                else:
                    stem = f'{did}:i{index}'; iid = stem; suffix = 1
                    while iid in original_ids or iid in kept:
                        iid = f'{stem}_{suffix}'; suffix += 1
                kept.add(iid)
                new_interfaces.append({**deepcopy(radio), 'interface_id': iid, 'device_id': did,
                                       'site_id': site['site_id'], 'interface_profile': name})
            new_ids = {i['interface_id'] for i in new_interfaces}
            removed.update(i['interface_id'] for i in owned if i['interface_id'] not in new_ids)
            kept.difference_update(removed)
            connected = profile.get('connected', False)
            _check(type(connected) is bool and type(profile.get('can_route', False)) is bool,
                   'Replacement connectivity/routing defaults must be booleans.')
            replacement = {**metadata, **{k: deepcopy(v) for k, v in profile.items() if k not in {'interfaces', 'device_id', 'site_id', 'device_profile'}}}
            replacement.update(device_id=did, site_id=site['site_id'], device_profile=profile_id,
                               connected=connected, can_route=profile.get('can_route', False),
                               rank=profile.get('rank', 0 if connected else None))
            if 'mount_height_m' in assignments[did]:
                replacement.setdefault('mount_height_m', assignments[did]['mount_height_m'])
            device.clear(); device.update(replacement)
            updated_interfaces.extend(new_interfaces)
        site['interfaces'] = updated_interfaces
    all_interfaces = {i['interface_id']: i for s in config['sites'] for i in s['interfaces']}
    wiring = Wiring(groups, original_interfaces, all_interfaces) if groups else None
    links, affected, seen = [], [], set()
    details = {frozenset((e['src'], e['dst'])): e for e in topology.get('metric_edges', [])}
    for raw in [*config.get('net', {}).get('candidate_edges', []), *topology.get('planned_edges', [])]:
        edge = {**deepcopy(details.get(frozenset((raw['src'], raw['dst'])), {})), **deepcopy(raw)}
        a, b = edge['src'], edge['dst']; pair = frozenset((a, b))
        if pair in seen:
            continue
        seen.add(pair)
        mapped = wiring and any(original_interfaces.get(i, {}).get('device_id') in groups for i in (a, b))
        if mapped and edge.get('kind', 'rf') == 'rf':
            _check(a in original_interfaces and b in original_interfaces, 'Unknown original RF endpoint.')
            a, b = wiring.endpoint(a, b), wiring.endpoint(b, a)
            edge.update(src=a, dst=b)
        reason = None
        if a not in all_interfaces or b not in all_interfaces:
            reason = 'interface_replaced'
        elif edge.get('kind', 'rf') == 'rf' and (all_interfaces[a].get('tech') != all_interfaces[b].get('tech') or all_interfaces[a].get('freq_mhz') != all_interfaces[b].get('freq_mhz')):
            reason = 'incompatible_replacement_radios'
        if reason and mapped:
            raise ReplacementSetError(f'Cannot preserve {a} to {b}: {reason}')
        if reason:
            affected.append({'src': a, 'dst': b, 'reason': reason}); continue
        if edge.get('kind', 'rf') != 'internal':
            edge.pop('metric', None)  # Preserve connectivity offers, not old calculated costs.
        links.append(edge)
    if wiring:
        wiring.finish(links)
    net = config.setdefault('net', {})
    if links:
        net['candidate_edges'] = links
    else:
        net.pop('candidate_edges', None)
    overrides = config.get('overrides', {}).get('interfaces', {})
    for iid in changed:
        overrides.pop(iid, None)
    return affected


def _snapshot_bytes(document):
    return (json.dumps(_json_values(document), sort_keys=True, allow_nan=False, indent=2)+'\n').encode()


def prepare_replacement_project(source, destination, *, recipe, result=None,
                                equipment_evidence=None, overwrite=False, reapply=False):
    """Derive embedded instances from an original resolved existing network.

    Existing projects require explicit overwrite, even for identical inputs.
    overwrite=True backs up existing inputs and generated outputs before replacing
    the derived project. reapply is retained as a compatibility alias.
    Source accepts a resolved snapshot, bundle, JSON path, or project folder.
    No CSV expansion, local planning, or previous CISEI solve is required.
    """
    _check(type(reapply) is bool, 'reapply must be a boolean.')
    _check(type(overwrite) is bool, 'overwrite must be a boolean.')
    overwrite = overwrite or reapply
    network = read_existing_network(source, result=result)
    source_folder = network.source_path
    destination = Path(destination).expanduser().absolute()
    recipe_path = Path(recipe).expanduser().absolute()
    _check(destination.resolve() == destination, 'Destination must not follow symlinks.')
    if network.source_is_folder:
        _check(source_folder != destination and source_folder not in destination.parents and destination not in source_folder.parents,
               'Original and derived projects must be separate, non-nested folders.')
    elif network.source_file is not None:
        _check(destination not in network.source_file.parents, 'Destination must not contain the original snapshot file.')
    extension = read_replacement_recipe(recipe_path); recipe_bytes = recipe_path.read_bytes()
    original = network.scenario; saved = network.result
    _check_catalog(original, extension)
    actions = extension.get('replacement', [])
    _check(actions, 'Project preparation requires at least one replacement action.')
    _check(equipment_evidence is None, 'SQL selections use canonical snapshot records; equipment_evidence overrides are not supported.')
    config = _merge(original, extension)
    config.pop('build_report', None); config.pop('instances', None)
    plan, affected = _resolve(network, config)
    assignments = {a['id']: a for a in plan['assignments']}
    # Resolved placements and instances are already embedded; do not reapply CSV or placement files.
    config.pop('antenna_placements', None)
    metric_files = extension.get('files', {}).get('metrics', {})
    config['files'] = {'metrics': metric_files} if metric_files else {}
    for tech in metric_files:
        _check(tech not in extension.get('metrics', {}), 'Metric declared inline and as a file.')
        config.get('metrics', {}).pop(tech, None)
    if not config.get('metrics'):
        config.pop('metrics', None)
    inputs = {name: _input(recipe_path.parent, name) for name in metric_files.values()}
    for role, section in (('attached_equipment', config.get('attachments')),
                          ('poles', config.get('mesh', {}).get('poles'))):
        if isinstance(section, dict) and section.get('source'):
            _check(source_folder is not None, 'Referenced inventories require a source folder.')
            name = section.pop('source')
            inputs[name] = _input(source_folder, name)
            config['files'][role] = name
    reserved = {'scenario.toml', 'extension.toml', 'replacement_report.json', 'source_network.json'}
    _check(not any(name in reserved or name.startswith('.') for name in inputs), 'Companion path conflicts with authoring artifacts.')
    allowed = {recipe_path} | {_input(recipe_path.parent, name) for name in metric_files.values()}
    prepared = False
    if destination.exists():
        _check(destination.is_dir() and not any(p.is_symlink() for p in destination.rglob('*')), 'Destination must be a directory without symlinks.')
        prepared = bool({p for p in destination.rglob('*') if p.is_file()} - allowed)
    _check(not prepared or overwrite,
           'Destination already contains a project. Open it or use overwrite=True to back up and regenerate.')
    source_document = {'scenario': original, 'result': saved}
    source_bytes = _snapshot_bytes(source_document)
    report = {'format': 'cisei-replacement-set-project', 'version': 1,
              'source_project': str(source_folder) if source_folder is not None else None,
              'destination_project': str(destination), 'source_network_sha256': sha256(source_bytes).hexdigest(),
              'recipe_sha256': sha256(recipe_bytes).hexdigest(), 'sets': plan['sets'], 'diagnostics': plan['diagnostics'],
              'assignments': plan['assignments'], 'changed_count': len(assignments), 'selection_preview': plan,
              'affected_links': affected}
    report['replacements'] = [{'equipment_id': row['device_id'], 'site_id': row['site_id'],
        'old_profile': row.get('device_profile'), 'new_profile': assignments.get(row['device_id'], {}).get('replace_with', row.get('device_profile')),
        'rule_index': assignments.get(row['device_id'], {}).get('replacement_index')} for row in network.tables()['devices']]
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.replacement-sets-', dir=destination.parent) as temporary:
        stage = Path(temporary)
        for name, path in inputs.items():
            target = stage / name; target.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(path, target)
        (stage / 'scenario.toml').write_text(tomlkit.dumps(_toml_values(config)))
        (stage / 'extension.toml').write_bytes(recipe_bytes)
        (stage / 'source_network.json').write_bytes(source_bytes)
        (stage / 'replacement_report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
        if prepared:
            return _reapply_prepared(stage, destination, report)
        if not destination.exists():
            os.rename(stage, destination)
        else:
            created = []
            try:
                for path in stage.rglob('*'):
                    if not path.is_file():
                        continue
                    target = destination / path.relative_to(stage)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target in allowed and target.exists():
                        _check(target.resolve() == target.absolute() and target.read_bytes() == path.read_bytes(), 'Recipe asset changed during preparation.')
                    else:
                        os.link(path, target); created.append((target, target.stat().st_ino))
            except Exception:
                for path, inode in reversed(created):
                    if path.exists() and not path.is_symlink() and path.stat().st_ino == inode:
                        path.unlink()
                raise
    return report
