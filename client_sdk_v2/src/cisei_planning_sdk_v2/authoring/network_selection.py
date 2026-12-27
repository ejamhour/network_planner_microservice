"""Read-only SQL groups over canonical existing-network records.

SQLite is an ephemeral query engine, not another project store. It receives
copies of the original snapshot and is discarded after the preview.
"""
from copy import deepcopy
import json
from math import asin, cos, inf, isfinite, radians, sin, sqrt
import re
import sqlite3

from .existing_network import read_existing_network
from .errors import ReplacementSetError


BASE_COLUMNS = {
    'sites': ('site_id', 'lat', 'lon', 'x', 'y', 'kind'),
    'devices': ('device_id', 'site_id', 'device_profile', 'connected', 'can_route', 'rank', 'mount_height_m'),
    'interfaces': ('interface_id', 'device_id', 'site_id', 'interface_profile', 'tech', 'freq_mhz',
                   'tx_power_dbm', 'antenna_id', 'enabled', 'can_relay', 'medium', 'max_links'),
    'rpl_nodes': ('node_id', 'device_id', 'site_id', 'tech', 'connected', 'rank', 'enabled'),
    'interface_inventory': ('node_id', 'device_id', 'site_id', 'tech', 'connected', 'rank', 'enabled'),
    'planned_nodes': ('node_id', 'device_id', 'site_id', 'parent', 'rank', 'advertised_rank', 'alternate_parents'),
    'planned_edges': ('src', 'dst', 'metric'),
    'metric_edges': ('src', 'dst', 'metric', 'kind', 'tech'),
    'candidate_edges': ('src', 'dst', 'metric', 'kind', 'tech'),
}
# Views retain interface identity: equipment with multiple radios has multiple
# rank/link rows. No implicit aggregation or substitution of secondary parents.
STANDARD_VIEWS = {
    'equipment': """SELECT d.*, s.lat, s.lon FROM devices d
                     LEFT JOIN sites s ON s.site_id=d.site_id""",
    'equipment_rank': """SELECT i.device_id, i.site_id, i.interface_id, i.tech,
        n.rank, n.parent AS parent_interface_id
        FROM interfaces i JOIN planned_nodes n ON n.node_id=i.interface_id""",
    'preferred_links': """SELECT i.device_id, i.site_id, i.interface_id, i.tech,
        n.parent AS parent_interface_id, p.device_id AS parent_device_id, e.metric
        FROM interfaces i JOIN planned_nodes n ON n.node_id=i.interface_id
        LEFT JOIN interfaces p ON p.interface_id=n.parent
        LEFT JOIN planned_edges e ON
          (e.src=n.node_id AND e.dst=n.parent) OR
          (e.dst=n.node_id AND e.src=n.parent)
        WHERE n.parent IS NOT NULL""",
}

FUNCTIONS = {'distance_m', 'coalesce', 'ifnull', 'nullif', 'abs', 'round', 'lower', 'upper',
             'length', 'trim', 'ltrim', 'rtrim', 'substr', 'substring', 'instr', 'replace',
             'like', 'glob', 'json_extract', 'json_type', 'json_valid', 'json_array_length'}


def _check(condition, message):
    if not condition:
        raise ReplacementSetError(message)


def _quote(name):
    return '"' + name.replace('"', '""') + '"'


def _value(value):
    if isinstance(value, (dict, list)):
        def json_value(item):
            if isinstance(item, dict):
                return {k: json_value(v) for k, v in item.items()}
            if isinstance(item, list):
                return [json_value(v) for v in item]
            return None if isinstance(item, float) and not isfinite(item) else item
        return json.dumps(json_value(value), allow_nan=False, sort_keys=True)
    _check(value is None or isinstance(value, (str, bytes, int, float)), 'SQL snapshot contains an unsupported attribute type.')
    return value


def _distance(lat1, lon1, lat2, lon2):
    values = (lat1, lon1, lat2, lon2)
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and isfinite(v) for v in values):
        return None
    if abs(lat1) > 90 or abs(lat2) > 90 or abs(lon1) > 180 or abs(lon2) > 180:
        return None
    a, b, c, d = map(radians, values)
    h = sin((c-a)/2)**2 + cos(a)*cos(c)*sin((d-b)/2)**2
    return 6371008.8 * 2 * asin(sqrt(min(1.0, max(0.0, h))))


def select_network_groups(source, sets, *, views=None, replacements=(), profiles=None, result=None,
                          max_query_steps=10_000_000):
    """Preview named SELECT groups and ordered equipment assignments.

    sets maps names to {select: SQL}. Each SELECT returns one device_id column.
    A prior group is a relation containing its selected original device records.
    Each replacement uses from_set or device_id with replace_with. First assignment wins.
    No files are written and no instance is modified.
    """
    network = read_existing_network(source, result=result)
    _check(isinstance(sets, dict), 'sets must be a table of named SELECT queries.')
    _check(type(max_query_steps) is int and max_query_steps > 0, 'max_query_steps must be positive.')
    _check(isinstance(replacements, (list, tuple)), 'replacement must be an ordered array.')
    views = {} if views is None else views
    _check(isinstance(views, dict), 'views must be a table of named SELECT queries.')
    tables = network.tables()
    devices = {d['device_id']: d for d in tables['devices']}
    profiles = network.scenario.get('devices', {}) if profiles is None else profiles
    _check(isinstance(profiles, dict), 'Equipment profiles must be a table.')
    reserved = set(BASE_COLUMNS) | set(STANDARD_VIEWS)
    for name, definition in [*views.items(), *sets.items()]:
        _check(isinstance(name, str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', name)
               and name.casefold() not in {n.casefold() for n in reserved}
               and not name.casefold().startswith('sqlite_'), 'Selection names must be unique SQL identifiers, distinct from snapshot tables.')
        reserved.add(name)
        _check(isinstance(definition, dict) and set(definition) == {'select'}
               and isinstance(definition['select'], str) and definition['select'].strip(),
               f'Set {name} requires one nonempty select query.')
    metadata = network.result or {}
    parameters = {'infinity': inf, 'has_calculated_solution': bool(metadata.get('project_run'))
                  and metadata.get('topology_origin') != 'installed'}

    if not sets and not views and replacements and all(
            isinstance(r, dict) and 'device_id' in r for r in replacements):
        return _assign(devices, profiles, replacements, {}, {}, [], {}, {}, parameters)
    connection = sqlite3.connect(':memory:')
    schema = {}; memberships = {}; groups = {}; diagnostics = []
    try:
        def materialize(name, rows, columns):
            names = list(dict.fromkeys([*columns, *(k for row in rows for k in row)]))
            _check(all(isinstance(n, str) and n for n in names) and len({n.casefold() for n in names}) == len(names),
                   f'Ambiguous attribute names in {name}.')
            connection.execute(f'CREATE TABLE {_quote(name)} (' + ','.join(_quote(n) for n in names) + ')')
            connection.executemany(f'INSERT INTO {_quote(name)} VALUES (' + ','.join('?' for _ in names) + ')',
                                   [tuple(_value(row.get(n)) for n in names) for row in rows])
            schema[name] = names
        for name, columns in BASE_COLUMNS.items():
            materialize(name, tables[name], columns)
        for name, sql in STANDARD_VIEWS.items():
            connection.execute(f'CREATE VIEW {_quote(name)} AS {sql}')
            schema[name] = [column[0] for column in connection.execute(f'SELECT * FROM {_quote(name)} LIMIT 0').description]
        for name, definition in views.items():
            sql = definition['select']
            _check(len(sql) <= 100_000 and re.match(r'^\s*(?:(?:--[^\n]*(?:\n|$)|/\*.*?\*/)\s*)*(SELECT|WITH)\b', sql, re.I | re.S),
                   f'View {name} must contain one read-only SELECT query.')
            try:
                connection.execute(f'CREATE VIEW {_quote(name)} AS {sql}')
            except sqlite3.Error as exc:
                raise ReplacementSetError(f'View {name}: {exc}.') from exc
        connection.create_function('distance_m', 4, _distance, deterministic=True)
        connection.commit()
        allowed_tables = set(BASE_COLUMNS) | set(STANDARD_VIEWS) | set(views)
        def authorize(action, first, second, database, origin):
            if action == sqlite3.SQLITE_SELECT:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_READ and first in allowed_tables:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_FUNCTION and (second or first or '').casefold() in FUNCTIONS:
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        for name, definition in sets.items():
            sql = definition['select']
            _check(len(sql) <= 100_000 and re.match(r'^\s*(?:(?:--[^\n]*(?:\n|$)|/\*.*?\*/)\s*)*(SELECT|WITH)\b', sql, re.I | re.S),
                   f'Set {name} must contain one read-only SELECT query.')
            ticks = 0
            def progress():
                nonlocal ticks
                ticks += 1000
                return int(ticks > max_query_steps)
            connection.set_authorizer(authorize)
            connection.set_progress_handler(progress, 1000)
            try:
                cursor = connection.execute(sql, parameters)
                _check([c[0] for c in cursor.description or []] == ['device_id'],
                       f'Set {name} must return exactly one column named device_id.')
                selected = set()
                for (identifier,) in cursor:
                    _check(isinstance(identifier, str) and identifier in devices,
                           f'Set {name} returned an unknown equipment device_id.')
                    selected.add(identifier)
            except sqlite3.Error as exc:
                raise ReplacementSetError(f'Set {name}: {exc}. Use original snapshot tables or an earlier named set; only read-only SELECTs and supported functions are allowed.') from exc
            finally:
                connection.set_authorizer(None)
                connection.set_progress_handler(None, 0)
            ids = [identifier for identifier in devices if identifier in selected]
            memberships[name] = ids
            records = [devices[identifier] for identifier in ids]
            groups[name] = {'device_ids': ids, 'devices': deepcopy(records), 'count': len(ids), 'select': sql}
            diagnostics.append({'stage': 'set', 'name': name, 'selected_ids': ids})
            materialize(name, records, schema['devices'])
            connection.commit()
            allowed_tables.add(name)
        # Resolve even unused views under the same read-only authorizer. SQLite
        # rejects circular/unknown references and bound parameters in view SQL.
        connection.set_authorizer(authorize)
        try:
            for name in views:
                cursor = connection.execute(f'SELECT * FROM {_quote(name)} LIMIT 0')
                schema[name] = [c[0] for c in cursor.description]
        except sqlite3.Error as exc:
            raise ReplacementSetError(f'View {name}: {exc}. Only snapshot relations, named groups and supported read-only functions are allowed.') from exc
        finally:
            connection.set_authorizer(None)
        return _assign(devices, profiles, replacements, memberships, groups, diagnostics, views, schema, parameters)
    finally:
        connection.close()


def _assign(devices, profiles, replacements, memberships, groups, diagnostics, views, schema, parameters):
    assignments = []; assigned = set()
    for index, action in enumerate(replacements):
        _check(isinstance(action, dict) and set(action) in (
            {'from_set', 'replace_with'}, {'device_id', 'replace_with'}),
            'Use exactly one of device_id or from_set with replace_with.')
        selector = 'device_id' if 'device_id' in action else 'from_set'
        name, target = action[selector], action['replace_with']
        source = devices if selector == 'device_id' else memberships
        _check(isinstance(name, str) and name in source, f'Unknown {selector}: {name}')
        _check(isinstance(target, str) and isinstance(profiles.get(target), dict), 'Replacement references an unknown equipment profile.')
        ids, excluded = [], []
        for identifier in ([name] if selector == 'device_id' else memberships[name]):
            if identifier in assigned:
                excluded.append({'device_id': identifier, 'reason': 'already_assigned'})
            elif devices[identifier].get('device_profile') == target:
                assigned.add(identifier)
                excluded.append({'device_id': identifier, 'reason': 'same_profile'})
            else:
                assignments.append({'id': identifier, 'original': devices[identifier].get('device_profile'),
                                    'replace_with': target, 'replacement_index': index})
                assigned.add(identifier); ids.append(identifier)
        diagnostics.append({'stage': 'replacement', 'index': index, selector: name,
                            'replace_with': target, 'selected_ids': ids, 'excluded': excluded})
    return {'format': 'cisei-network-selection-preview', 'version': 1, 'sets': memberships,
            'groups': groups, 'assignments': assignments, 'diagnostics': diagnostics,
            'views': deepcopy(views), 'schema': schema, 'parameters': {'has_calculated_solution': parameters['has_calculated_solution']}}
