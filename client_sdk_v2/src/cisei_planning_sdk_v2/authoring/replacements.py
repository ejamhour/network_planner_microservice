"""Prepare ordinary project inputs using ordered equipment replacement rules."""
from copy import deepcopy
import csv
from hashlib import sha256
import io
import json
from math import isfinite
import os
from pathlib import Path, PureWindowsPath
import shutil
from tempfile import TemporaryDirectory

import tomlkit


SECTIONS = {'scenario', 'antennas', 'antenna_library', 'interfaces', 'devices', 'metrics', 'net', 'replacement'}
RULE_FIELDS = {'name', 'profile', 'replace_with', 'tags', 'rank_lte'}


def _merge(base, changes):
    result = deepcopy(base)
    for key, value in changes.items():
        result[key] = _merge(result[key], value) if isinstance(value, dict) and isinstance(result.get(key), dict) else deepcopy(value)
    return result


def _input(folder, name):
    if not isinstance(name, str) or not name or '\\' in name or PureWindowsPath(name).anchor:
        raise ValueError('Input references must be project-relative paths.')
    relative = Path(name)
    if relative.is_absolute() or '..' in relative.parts or relative == Path('.') or '.session.json' in relative.parts:
        raise ValueError('Input references must stay inside the source project.')
    path = folder / relative
    if path.resolve() != path.absolute() or not path.is_file():
        raise ValueError(f'Input is missing or follows a symlink: {name}')
    return path


def _paths(value):
    if isinstance(value, str): yield value
    elif isinstance(value, dict):
        for item in value.values(): yield from _paths(item)
    elif isinstance(value, list):
        for item in value: yield from _paths(item)
    else: raise ValueError('Declared files must contain paths, lists or tables.')


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def prepare_derived_project(source, destination, *, recipe, result=None):
    """Write a new derived input bundle; never call the server or compile a scenario.

    source accepts a folder or SDK Project handle. destination must be empty,
    absent, or contain only this exact extension.toml. Matching is first-match
    against original CSV rows. Rank predicates read saved result.json (or the
    provided dictionary/path), never assign source ranks to replacement nodes.
    Existing generated studies are never overwritten. No installed/fixed-link,
    connected/rank action, cache copy or topology-import mode is supported.
    """
    source = Path(getattr(source, 'path', source)).expanduser().absolute()
    destination = Path(destination).expanduser().absolute()
    if source.resolve() != source or destination.resolve() != destination:
        raise ValueError('Project paths must not follow symlinks.')
    if source == destination or source in destination.parents or destination in source.parents:
        raise ValueError('Source and destination must be separate project directories.')
    recipe_path = Path(recipe).expanduser().absolute()
    if recipe_path.resolve() != recipe_path or not recipe_path.is_file():
        raise ValueError('Recipe must be an existing non-symlink file.')
    recipe_bytes = recipe_path.read_bytes()
    if destination.exists():
        allowed = {destination / 'extension.toml'} if recipe_path == destination / 'extension.toml' else set()
        if not destination.is_dir() or set(destination.iterdir()) - allowed:
            raise FileExistsError('Phase 2 is already prepared or the destination contains files. Skip preparation to review/reopen the existing study; choose a new empty directory to prepare a different study.')
    original_bytes = _input(source, 'scenario.toml').read_bytes()
    original = tomlkit.parse(original_bytes.decode('utf-8')).unwrap()
    extension = tomlkit.parse(recipe_bytes.decode('utf-8')).unwrap()
    if set(extension) - SECTIONS:
        raise ValueError('Unsupported recipe sections. Topology/fixed-link modes and source/instance overrides are not supported.')
    if set(extension.get('replacement', {})) != {'rules'}:
        raise ValueError('Recipe requires ordered [[replacement.rules]].')
    rules = extension.pop('replacement')['rules']
    if not isinstance(rules, list) or not rules:
        raise ValueError('Recipe requires at least one replacement rule.')
    if set(extension.get('net', {})) - {'connectivity'} or original.get('net', {}).get('candidate_edges'):
        raise ValueError('Replacement preparation supports connectivity rules, not installed/fixed candidate links.')
    if original.get('sites') or original.get('instances', {}).get('source'):
        raise ValueError('Source must use SDK v2 CSV inputs declared in [files].nodes.')
    instances = original.get('instances', {})
    if instances.get('format', 'csv') != 'csv':
        raise ValueError('Replacement preparation requires CSV instances.')
    node_file = original.get('files', {}).get('nodes')
    csv_bytes = _input(source, node_file).read_bytes()
    reader = csv.DictReader(io.StringIO(csv_bytes.decode('utf-8-sig'), newline=''))
    fields = list(reader.fieldnames or [])
    column = instances.get('profile_column', 'device_profile')
    if len(set(fields)) != len(fields) or not {'site_id', column}.issubset(fields):
        raise ValueError('CSV requires unique headers, site_id and the configured profile column.')
    rows = list(reader)
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError('CSV row width does not match its headers.')
    ids = [row['site_id'].strip() for row in rows]
    if any(not name for name in ids) or len(set(ids)) != len(ids):
        raise ValueError('CSV requires nonempty unique site IDs.')
    config = _merge(original, extension)
    profiles = config.get('devices', {})
    if any(row[column] not in original.get('devices', {}) for row in rows):
        raise ValueError('Source CSV references an unknown device profile.')
    for rule in rules:
        if (not isinstance(rule, dict) or set(rule) - RULE_FIELDS
                or rule.get('profile') not in original.get('devices', {})
                or rule.get('replace_with') not in profiles):
            raise ValueError('Invalid replacement rule. Only profile, replace_with, name, tags and rank_lte are supported; connected/rank actions are not.')
        if 'rank_lte' in rule and not _finite(rule['rank_lte']):
            raise ValueError('rank_lte must be a finite numeric upper bound.')
        if not isinstance(rule.get('tags', {}), dict) or set(rule.get('tags', {})) - set(fields):
            raise ValueError('Rule tags must reference existing CSV columns.')
    needs_rank = any('rank_lte' in rule for rule in rules)
    saved = None
    if needs_rank:
        saved = result if result is not None else source / 'result.json'
        if isinstance(saved, (str, Path)):
            saved = json.loads(Path(saved).read_text(encoding='utf-8'))
        if not isinstance(saved, dict) or not isinstance(saved.get('planned_nodes'), list) or not saved['planned_nodes']:
            raise ValueError('Rank predicates require a solved source result with planned_nodes.')
        # Identity checks protect against accidentally selecting another study.
        owners = {f"{row['site_id']}:d0:i{i}": row['site_id'] for row in rows
                  for i, _ in enumerate(original['devices'][row[column]].get('interfaces', []))}
        expected = set(owners)
        actual = saved.get('rpl_nodes', [])
        if not actual or {node['node_id'] for node in actual} != expected:
            raise ValueError('Source result interface identities do not match the source input inventory.')
        if any(node.get('node_id') not in expected or node.get('site_id') != owners[node['node_id']] for node in saved['planned_nodes']):
            raise ValueError('Source planned-node identities do not match the input inventory.')
    ranks = {}
    for node in (saved or {}).get('planned_nodes', []):
        ranks.setdefault(node['site_id'], []).append(node.get('rank'))
    output = []
    assignments = []
    for row in rows:
        changed = dict(row)
        chosen = None
        values = ranks.get(row['site_id'], [])
        for index, rule in enumerate(rules):
            if row[column] != rule['profile'] or any(str(row[key]).strip().casefold() != str(value).strip().casefold() for key, value in rule.get('tags', {}).items()):
                continue
            if 'rank_lte' in rule:
                if len(values) > 1:
                    raise ValueError(f"Ambiguous source rank for {row['site_id']}; use profile/tag predicates for multi-interface devices.")
                if not values or not _finite(values[0]) or values[0] > rule['rank_lte']:
                    continue
            chosen = index
            changed[column] = rule['replace_with']
            profile = profiles[rule['replace_with']]
            for key, default in (('kind', 'field'), ('can_route', False), ('connected', False)):
                changed[key] = profile.get(key, default)
            connected = changed['connected']
            if not isinstance(connected, bool) or not isinstance(changed['can_route'], bool):
                raise ValueError('Replacement profile connected/can_route defaults must be booleans.')
            initial_rank = profile.get('rank', 0.0 if connected else None)
            if (connected and not _finite(initial_rank)) or (not connected and initial_rank is not None):
                raise ValueError('Replacement profile rank must be finite for a connected device and omitted for an unconnected device.')
            changed['rank'] = initial_rank if connected else ''
            for name in ('kind', 'can_route', 'connected', 'rank'):
                if name not in fields: fields.append(name)
            break
        assignments.append({'site_id': row['site_id'], 'old_profile': row[column], 'new_profile': changed[column],
            'rule_index': chosen, 'rule': rules[chosen].get('name') if chosen is not None else None,
            'source_rank': values[0] if len(values) == 1 and _finite(values[0]) else None})
        output.append(changed)
    # Added CSV columns must not blank out profile defaults on unmatched rows.
    for row in output:
        profile = profiles[row[column]]
        for name, default in (('kind', 'field'), ('can_route', False), ('connected', False)):
            if name in fields and name not in row:
                row[name] = profile.get(name, default)
        if 'rank' in fields and 'rank' not in row:
            row['rank'] = profile.get('rank', 0.0) if profile.get('connected', False) else ''
    # Cross-reference checks are authoring feedback, not server validation/compilation.
    for profile in profiles.values():
        for interface in profile.get('interfaces', []):
            radio = config.get('interfaces', {}).get(interface)
            if not isinstance(radio, dict) or radio.get('antenna_id') not in config.get('antennas', {}):
                raise ValueError('Device profiles must reference declared radios and antennas.')
    files = list(_paths(config.get('files', {})))
    if len(files) != len(set(files)):
        raise ValueError('Declared companion paths must be unique.')
    inputs = {name: _input(source, name) for name in files}
    reserved = {'scenario.toml', 'extension.toml', 'replacement_report.json'}
    if any(name in reserved or name.startswith('.') for name in files):
        raise ValueError('Declared files conflict with preparation artifacts.')
    report = {'format': 'cisei-replacement-report', 'version': 1, 'source_project': str(source),
        'destination_project': str(destination), 'nodes_file': node_file,
        'source_scenario_sha256': sha256(original_bytes).hexdigest(), 'source_nodes_sha256': sha256(csv_bytes).hexdigest(),
        'recipe_sha256': sha256(recipe_bytes).hexdigest(),
        'source_result_sha256': sha256(json.dumps(saved, sort_keys=True, allow_nan=False).encode()).hexdigest() if saved is not None else None,
        'replacements': assignments, 'changed_count': sum(row['rule_index'] is not None for row in assignments)}
    destination.parent.mkdir(parents=True, exist_ok=True)
    created = []
    with TemporaryDirectory(prefix='.replacement-', dir=destination.parent) as temporary:
        stage = Path(temporary)
        for name, path in inputs.items():
            target = stage / name; target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        with (stage / node_file).open('w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader(); writer.writerows(output)
        (stage / 'scenario.toml').write_text(tomlkit.dumps(config), encoding='utf-8')
        (stage / 'extension.toml').write_bytes(recipe_bytes)
        (stage / 'replacement_report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
        if not destination.exists():
            os.rename(stage, destination)
        else:
            try:
                for path in stage.rglob('*'):
                    if not path.is_file(): continue
                    target = destination / path.relative_to(stage)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target == recipe_path:
                        if target.read_bytes() != recipe_bytes: raise FileExistsError('Recipe changed during preparation.')
                        continue
                    os.link(path, target)  # Exclusive publication; never overwrite existing files.
                    created.append((target, path.stat().st_ino))
            except Exception:
                for target, inode in reversed(created):
                    if target.exists() and target.stat().st_ino == inode: target.unlink()
                raise
    return report
