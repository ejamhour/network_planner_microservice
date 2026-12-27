"""Expand explicit replacement recipes into ordinary device and edge records."""
from math import isfinite

from .errors import ReplacementSetError


def check(ok, message):
    if not ok:
        raise ReplacementSetError(message)


def expand(config, assignments, assemblies):
    """Allocate device IDs first. Relative dN aliases are local to one replacement."""
    profiles = config['devices']
    occupied = {d['device_id'] for s in config['sites'] for d in s['devices']}
    check(not assemblies.keys() & profiles.keys(), 'Assembly name conflicts with a device profile.')
    for name, spec in assemblies.items():
        check(isinstance(spec, dict) and set(spec) <= {'devices', 'internal_links'},
              f'Invalid assembly {name}.')
        members = spec.get('devices')
        check(isinstance(members, list) and members and
              all(isinstance(p, str) and p in profiles for p in members),
              f'Assembly {name} requires known device profiles.')
        check(isinstance(spec.get('internal_links', []), list), 'Expected an internal_links array.')

    expanded = dict(assignments)
    groups = {}
    for site in config['sites']:
        for device in list(site['devices']):
            did = device['device_id']
            action = assignments.get(did)
            if not action:
                continue
            name = action['replace_with']
            if name not in assemblies and 'link_assignment' not in action:
                continue
            spec = assemblies.get(name, {'devices': [name]})
            ids = [did]
            index = 1
            for profile in spec['devices'][1:]:
                while f"{site['site_id']}:d{index}" in occupied:
                    index += 1
                new_id = f"{site['site_id']}:d{index}"
                occupied.add(new_id)
                ids.append(new_id)
                site['devices'].append({'device_id': new_id, 'site_id': site['site_id']})
            for member, profile in zip(ids, spec['devices']):
                expanded[member] = {'replace_with': profile}
                if 'mount_height_m' in device:
                    expanded[member]['mount_height_m'] = device['mount_height_m']
            action['device_ids'] = ids
            groups[did] = (action, spec)
    return expanded, groups


class Wiring:
    """Resolve both original endpoints before modifying any edge."""
    def __init__(self, groups, original, interfaces):
        self.original = original
        self.routes = {}
        self.internal = []
        self.used = set()
        for did, (action, spec) in groups.items():
            aliases = {}
            for d, member in enumerate(action['device_ids']):
                radios = [i for i in interfaces.values() if i['device_id'] == member]
                for n, radio in enumerate(radios):
                    aliases[f'd{d}:i{n}'] = radio['interface_id']
            action['interface_ids'] = aliases
            routes = self.routes[did] = {}
            mapping = action.get('link_assignment', {})
            check(isinstance(mapping, dict), 'link_assignment must be a table.')
            for alias, peers in mapping.items():
                check(alias in aliases and isinstance(peers, list), f'Invalid assignment for {alias}.')
                iid = aliases[alias]
                check(interfaces[iid].get('medium', 'rf') == 'rf', f'{alias} is not RF.')
                for peer in peers:
                    check(isinstance(peer, str) and peer and peer not in routes,
                          f'Invalid or duplicate peer {peer} for {did}.')
                    routes[peer] = iid
            action['internal_links'] = []
            for link in spec.get('internal_links', []):
                check(isinstance(link, dict) and {'src', 'dst'} <= link.keys() <= {'src','dst','metric'}
                      and all(isinstance(link[k], str) and link[k] in aliases for k in ('src','dst')),
                      'Invalid internal link endpoints.')
                a, b = aliases[link['src']], aliases[link['dst']]
                cost = link.get('metric', 0.0)
                check(interfaces[a]['device_id'] != interfaces[b]['device_id'] and
                      type(cost) in (int, float) and isfinite(cost) and cost >= 0,
                      'Internal links require distinct devices and a nonnegative metric.')
                self.internal.append(dict(src=a, dst=b, kind='internal', metric=cost,
                                          connection_type='back_to_back', origin='installed_network'))
                action['internal_links'].append(self.internal[-1])

    def endpoint(self, source, peer):
        did = self.original[source]['device_id']
        if did not in self.routes:
            return source
        routes = self.routes[did]
        names = {peer, self.original[peer]['site_id']} & routes.keys()
        check(len(names) == 1, f'Assign RF link {source} to {peer} exactly once.')
        key = (did, names.pop())
        check(key not in self.used, f'Ambiguous peer {key[1]}. Specify original interface IDs.')
        self.used.add(key)
        return routes[key[1]]

    def finish(self, links):
        for did, routes in self.routes.items():
            for peer in routes:
                check((did, peer) in self.used, f'No matching RF link for {did} to {peer}.')
        pairs = set()
        for edge in links + self.internal:
            pair = frozenset((edge['src'], edge['dst']))
            check(len(pair) == 2 and pair not in pairs, f'Duplicate or self link: {edge}.')
            pairs.add(pair)
        links.extend(self.internal)
