"""Prepare ordinary project inputs using ordered equipment replacement rules."""
from copy import deepcopy
import csv
from hashlib import sha256
import io
import json
from math import isfinite, radians, sin, cos, asin, sqrt
import os
from pathlib import Path, PureWindowsPath
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4

import tomlkit


SECTIONS = {'scenario', 'antennas', 'antenna_library', 'interfaces', 'devices', 'metrics', 'net', 'replacement', 'files'}
RANK_BOUNDS = {'rank_lt', 'rank_lte', 'rank_gt', 'rank_gte'}
RULE_FIELDS = {'name', 'profile', 'replace_with', 'tags', 'rank_unreachable', 'nearest', *RANK_BOUNDS}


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


def _nearest_gateways(rows, output, assignments, rules, column):
    """Filter tentative gateway replacements by nearby terminal demand."""
    reports = []
    original_assignments = deepcopy(assignments)
    def position(row):
        try:
            lat, lon = float(row['lat']), float(row['lon'])
            if not isfinite(lat) or not isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
                raise ValueError
            return radians(lat), radians(lon)
        except (KeyError, ValueError, TypeError):
            raise ValueError(f"Nearest selection requires valid CSV lat/lon for site {row['site_id']}") from None
    def distance(a, b):
        lat1, lon1 = position(a); lat2, lon2 = position(b)
        value = sin((lat2-lat1)/2)**2 + cos(lat1)*cos(lat2)*sin((lon2-lon1)/2)**2
        return 6371008.8 * 2 * asin(sqrt(min(1.0, max(0.0, value))))
    for index, rule in enumerate(rules):
        if 'nearest' not in rule:
            continue
        option = rule['nearest']
        eligible = [i for i,a in enumerate(original_assignments) if a['rule_index']==index]
        targets = [i for i,a in enumerate(original_assignments) if a['new_profile']==option['target_profile']]
        selected, links, shortages = set(), [], []
        for target in targets:
            candidates = []
            nearest_distance = None
            for gateway in eligible:
                if gateway == target:
                    continue
                metres = distance(rows[target], rows[gateway])
                if metres > 0:
                    nearest_distance = metres if nearest_distance is None else min(nearest_distance, metres)
                if 0 < metres <= option['limit_m']:
                    candidates.append((metres, rows[gateway]['site_id'], gateway))
            chosen = sorted(candidates)[:option['count']]
            for metres, site, gateway in chosen:
                selected.add(gateway)
                links.append(dict(target_site=rows[target]['site_id'], gateway_site=site, distance_m=metres))
            if len(chosen) < option['count']:
                shortages.append(dict(site_id=rows[target]['site_id'], available=len(chosen), requested=option['count'],
                    nearest_eligible_distance_m=nearest_distance))
        for gateway in set(eligible)-selected:
            output[gateway] = dict(rows[gateway])
            assignments[gateway].update(new_profile=rows[gateway][column], rule_index=None, rule=None)
        reports.append(dict(rule_index=index, target_profile=option['target_profile'], count=option['count'],
            limit_m=option['limit_m'], distance_method='great_circle_lat_lon', eligible_gateways=len(eligible),
            selected_gateways=len(selected), target_count=len(targets), links=links, shortages=shortages))
    return reports


def prepare_derived_project(source, destination, *, recipe, result=None, reapply=False,
                            equipment_evidence=None):
    """Write a new derived input bundle; never call the server or compile a scenario.

    source accepts a folder or SDK Project handle. destination must be empty,
    absent, or contain only this exact extension.toml. Matching is first-match
    against original CSV rows. Rank predicates read saved result.json (or the
    provided dictionary/path), never assign source ranks to replacement nodes.
    Matching derived inputs are reused and their report is regenerated on rerun.
    reapply=True explicitly replaces prepared inputs, preserving prior inputs
    and generated outputs under .outputs/replacement-backups first. No installed/fixed-link,
    connected/rank action, cache copy or topology-import mode is supported.
    """
    if type(reapply) is not bool:
        raise TypeError('reapply must be a boolean')
    recipe_path = Path(recipe).expanduser().absolute()
    if recipe_path.resolve() != recipe_path or not recipe_path.is_file():
        raise ValueError('Recipe must be an existing non-symlink file.')
    recipe_bytes = recipe_path.read_bytes()
    document = tomlkit.parse(recipe_bytes.decode('utf-8')).unwrap()
    shape = document.get('replacement', {})
    if 'sets' in document or isinstance(shape, list) or isinstance(shape, dict) and ('transitions' in shape or 'sets' in shape):
        from .replacement_projects import prepare_replacement_project
        return prepare_replacement_project(source, destination, recipe=recipe_path,
            result=result, reapply=reapply, equipment_evidence=equipment_evidence)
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
    if equipment_evidence is not None:
        raise ValueError('equipment_evidence is supported by the replacement-set path only.')
    prepared = False
    if destination.exists():
        allowed = {destination / 'extension.toml'} if recipe_path == destination / 'extension.toml' else set()
        if not destination.is_dir():
            raise FileExistsError('Destination is not a project directory.')
        prepared = bool(set(destination.iterdir()) - allowed)
    original_bytes = _input(source, 'scenario.toml').read_bytes()
    original = tomlkit.parse(original_bytes.decode('utf-8')).unwrap()
    extension = tomlkit.parse(recipe_bytes.decode('utf-8')).unwrap()
    if set(extension) - SECTIONS:
        raise ValueError('Unsupported recipe sections. Topology/fixed-link modes and source/instance overrides are not supported.')
    recipe_files = extension.get('files', {})
    if not isinstance(recipe_files, dict) or set(recipe_files) - {'metrics'}:
        raise ValueError('Recipe [files] supports only metric-file declarations.')
    metric_files = recipe_files.get('metrics', {})
    if not isinstance(metric_files, dict):
        raise ValueError('Recipe [files.metrics] must map technologies to local files.')
    if destination.exists() and recipe_path.parent == destination:
        allowed = {recipe_path}
        for name in metric_files.values():
            asset = _input(recipe_path.parent, name)
            allowed.add(destination / asset.relative_to(destination).parts[0])
        prepared = bool(set(destination.iterdir()) - allowed)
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
    for tech in metric_files:
        if tech in extension.get('metrics', {}):
            raise ValueError('Recipe metric cannot be declared inline and as a file.')
        config.get('metrics', {}).pop(tech, None)
    if not config.get('metrics'):
        config.pop('metrics', None)
    profiles = config.get('devices', {})
    if any(row[column] not in original.get('devices', {}) for row in rows):
        raise ValueError('Source CSV references an unknown device profile.')
    for rule in rules:
        if (not isinstance(rule, dict) or set(rule) - RULE_FIELDS
                or rule.get('profile') not in original.get('devices', {})
                or rule.get('replace_with') not in profiles):
            raise ValueError('Invalid replacement rule field or equipment profile; connected/rank actions are not supported.')
        for bound in RANK_BOUNDS & rule.keys():
            if not _finite(rule[bound]):
                raise ValueError(f'{bound} must be a finite numeric bound.')
        if 'rank_unreachable' in rule:
            if type(rule['rank_unreachable']) is not bool:
                raise ValueError('rank_unreachable must be a boolean.')
            if RANK_BOUNDS & rule.keys():
                raise ValueError('Use separate rules for rank bounds and unreachable ranks.')
        if not isinstance(rule.get('tags', {}), dict) or set(rule.get('tags', {})) - set(fields):
            raise ValueError('Rule tags must reference existing CSV columns.')
        if 'nearest' in rule:
            nearest = rule['nearest']
            if (not isinstance(nearest, dict) or set(nearest) != {'target_profile','count','limit_m'}
                    or not isinstance(nearest['target_profile'], str) or nearest['target_profile'] not in profiles
                    or type(nearest['count']) is not int or nearest['count'] < 1
                    or not _finite(nearest['limit_m']) or nearest['limit_m'] <= 0):
                raise ValueError('nearest requires target_profile, positive integer count and positive finite limit_m.')
            if any(other['replace_with']==nearest['target_profile'] and 'nearest' in other for other in rules):
                raise ValueError('Nearest demand cannot depend on another nearest-selection rule.')
    needs_rank = any((RANK_BOUNDS | {'rank_unreachable'}) & rule.keys() for rule in rules)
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
            if (RANK_BOUNDS | {'rank_unreachable'}) & rule.keys():
                if len(values) > 1:
                    raise ValueError(f"Ambiguous source rank for {row['site_id']}; use profile/tag predicates for multi-interface devices.")
                finite = bool(values) and _finite(values[0])
                if 'rank_unreachable' in rule and rule['rank_unreachable'] != (not finite):
                    continue
                if RANK_BOUNDS & rule.keys():
                    if not finite:
                        continue
                    rank = values[0]
                    if (('rank_lt' in rule and not rank < rule['rank_lt']) or
                            ('rank_lte' in rule and not rank <= rule['rank_lte']) or
                            ('rank_gt' in rule and not rank > rule['rank_gt']) or
                            ('rank_gte' in rule and not rank >= rule['rank_gte'])):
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
    gateway_selection = _nearest_gateways(rows, output, assignments, rules, column)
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
    inputs = {name: _input(recipe_path.parent if name in metric_files.values() else source, name) for name in files}
    reserved = {'scenario.toml', 'extension.toml', 'replacement_report.json'}
    if any(name in reserved or name.startswith('.') for name in files):
        raise ValueError('Declared files conflict with preparation artifacts.')
    report = {'format': 'cisei-replacement-report', 'version': 1, 'source_project': str(source),
        'destination_project': str(destination), 'nodes_file': node_file,
        'source_scenario_sha256': sha256(original_bytes).hexdigest(), 'source_nodes_sha256': sha256(csv_bytes).hexdigest(),
        'recipe_sha256': sha256(recipe_bytes).hexdigest(),
        'source_result_sha256': sha256(json.dumps(saved, sort_keys=True, allow_nan=False).encode()).hexdigest() if saved is not None else None,
        'replacements': assignments, 'changed_count': sum(row['rule_index'] is not None for row in assignments)}
    if gateway_selection:
        report['gateway_selection'] = gateway_selection
    destination.parent.mkdir(parents=True, exist_ok=True)
    created = []
    with TemporaryDirectory(prefix='.replacement-', dir=destination.parent) as temporary:
        stage = Path(temporary)
        for name, path in inputs.items():
            target = stage / name; target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        with (stage / node_file).open('w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields, lineterminator='\n'); writer.writeheader(); writer.writerows(output)
        (stage / 'scenario.toml').write_text(tomlkit.dumps(config), encoding='utf-8')
        (stage / 'extension.toml').write_bytes(recipe_bytes)
        (stage / 'replacement_report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
        if prepared and reapply:
            return _reapply_prepared(stage, destination, report)
        if prepared:
            # Recompute first, then verify every derived input before touching the
            # report. Preserve all existing inputs, sessions and planning outputs.
            for path in stage.rglob('*'):
                if not path.is_file() or path.name == 'replacement_report.json':
                    continue
                target = destination / path.relative_to(stage)
                if target.resolve() != target.absolute() or not target.is_file():
                    raise FileExistsError('Prepared inputs are missing or changed. Use reapply=True to back up and regenerate, or choose a new empty project directory.')
                expected, actual = path.read_bytes(), target.read_bytes()
                if path.suffix in {'.toml', '.csv'}:
                    expected = expected.replace(b'\r\n', b'\n')
                    actual = actual.replace(b'\r\n', b'\n')
                if actual != expected:
                    raise FileExistsError('Prepared inputs differ from the current source and recipe. Use reapply=True to back up and regenerate, or choose a new empty project directory.')
            target = destination / 'replacement_report.json'
            if target.resolve() != target.absolute():
                raise ValueError('Report must not follow a symlink.')
            os.replace(stage / 'replacement_report.json', target)
            return report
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
                    if path.relative_to(stage).as_posix() in metric_files.values() and target.exists():
                        if target.read_bytes() != path.read_bytes():
                            raise FileExistsError('Metric file changed during preparation.')
                        continue
                    os.link(path, target)  # Exclusive publication; never overwrite existing files.
                    created.append((target, path.stat().st_ino))
            except Exception:
                for target, inode in reversed(created):
                    if target.exists() and target.stat().st_ino == inode: target.unlink()
                raise
    return report


def _reapply_prepared(stage, destination, report):
    """Publish a staged recipe result with a rollback copy and no stale outputs."""
    files = [path.relative_to(stage) for path in stage.rglob('*') if path.is_file()]
    generated = [Path(name) for name in ('compiled_scenario.json', 'result.json', 'outputs')
                 if (destination / name).exists()]
    backup = destination / '.outputs' / 'replacement-backups' / uuid4().hex
    for path in [backup, *(destination / name for name in files + generated)]:
        if path.resolve() != path.absolute() or not path.resolve().is_relative_to(destination.resolve()):
            raise ValueError('Reapplication paths must remain inside the project without symlinks')
    for name in files:
        target = destination / name
        if target.exists() and not target.is_file():
            raise ValueError(f'Reapplication target is not a file: {name}')
    report['previous_project_backup'] = backup.relative_to(destination).as_posix()
    (stage / 'replacement_report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    backup.mkdir(parents=True)
    existing, installed, moved = set(), [], []
    try:
        for name in files:
            target = destination / name
            if target.exists():
                saved = backup / 'inputs' / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(target, saved)
                existing.add(name)
        for name in generated:
            target = backup / 'generated' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            (destination / name).rename(target)
            moved.append(name)
        for name in files:
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(stage / name, target)
            installed.append(name)
    except Exception:
        for name in reversed(installed):
            if name in existing:
                shutil.copyfile(backup / 'inputs' / name, destination / name)
            else:
                (destination / name).unlink()
        for name in reversed(moved):
            (backup / 'generated' / name).rename(destination / name)
        raise
    return report
