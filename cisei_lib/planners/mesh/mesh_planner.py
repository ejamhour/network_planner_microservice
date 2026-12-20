"""Progressive mesh construction; no workspace or service-specific file access."""
from . import metric_reuse
from copy import deepcopy
from math import hypot, isfinite

from cisei_lib.planners.graph.graph_planner import GraphPlanner
from cisei_lib.planners.mesh.mesh_link_planner import MeshLinkPlanner
from cisei_lib.planners.shared.planning_scenario import PlanningScenario


class MeshPlanner:
    """Connect required interfaces progressively, proposing equipment on poles.

    Only original external accesses seed the global graph. Each local link
    study temporarily treats its destination as an access with the already
    accumulated rank. Optional poles never enter the network candidate graph
    until selected by a winning study. This is construction, not load balancing.
    """

    def __init__(self, scenario, *, geo, poles=None, parent_candidates=3,
                 corridor_m=1500.0, final_degree=3, preserve_planned_links=False, **link_options):
        if not isinstance(scenario, PlanningScenario):
            raise TypeError('MeshPlanner requires a PlanningScenario')
        for name, value in [('parent_candidates', parent_candidates), ('final_degree', final_degree)]:
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f'{name} must be a positive integer')
        if isinstance(corridor_m, bool) or not isfinite(corridor_m) or corridor_m < 0:
            raise ValueError('corridor_m must be finite and nonnegative')
        self.geo = geo
        self.request_options = dict(poles=deepcopy(poles or []), parent_candidates=parent_candidates,
                                    corridor_m=corridor_m, final_degree=final_degree, **link_options)
        self.preserve_planned_links = preserve_planned_links
        if preserve_planned_links:
            self.request_options["preserve_planned_links"] = True
        self.repeaters_added = False
        self.candidates_built = False
        self.pruned = False
        self.expanded_scenario = None
        self.result = None
        self.parent_candidates = parent_candidates
        self.corridor_m = float(corridor_m)
        self.final_degree = final_degree
        # Network construction must not discard collinear infrastructure just
        # because a single-link directional-sector heuristic excludes it.
        self.link_options = {'sector_exclusions': [], **link_options}
        self.assume_symmetric_features = link_options.get('assume_symmetric_features', False)
        self.threshold = float(link_options.get('segment_threshold', 2.0))
        if not isfinite(self.threshold) or self.threshold < 1:
            raise ValueError('segment_threshold must be finite and >= 1')
        self.hard_limit = link_options.get('hard_limit')
        if self.hard_limit is not None and (not isfinite(self.hard_limit) or self.hard_limit < self.threshold):
            raise ValueError('hard_limit must be finite and >= segment_threshold')
        # Canonical copies isolate both coordinate resolution and connectivity.
        self.config = scenario.to_config_dict(include_sites=True)
        self.config.pop('instances', None)
        self.config.pop('overrides', None)
        self.scenario = PlanningScenario.from_config_dict(self.config)
        for site in self.scenario.site_nodes.values():
            site.resolve_position(self.scenario.working_crs)
        self.config = self.scenario.to_config_dict(include_sites=True)
        self.graph = GraphPlanner(self.scenario)
        if any(MeshLinkPlanner.is_candidate(s) for s in self.scenario.site_nodes.values()):
            raise ValueError('Provide optional infrastructure separately as poles')
        self.original_sites = set(self.scenario.site_nodes)
        self.required = {n.node_id for n in self.graph.rpl_nodes}
        self.roots = {n.node_id for n in self.graph.rpl_nodes if n.connected}
        if not self.roots or not any(n.connected and n.rpl_relay for n in self.graph.rpl_nodes):
            raise ValueError('Mesh planning requires an enabled routing-capable external access')
        self.construction_metrics = {}
        self.metrics = {}
        self.attrs = {}
        self.selected_poles = set()
        self.steps = []
        self.iterations = []
        self.tried = set()
        self.expansion_status = None
        self.expansion_fingerprint = None
        self.expansion_scenario_fingerprint = None
        self.poles = self._pole_records(poles or [])
        internal = [deepcopy(rule) for rule in self.scenario.connectivity_rules.values()
                    if rule.get('kind', 'rf') == 'internal']
        if internal:
            config = deepcopy(self.config)
            config['net']['connectivity'] = internal
            self.graph = GraphPlanner(PlanningScenario.from_config_dict(config))
            self.graph.build_candidate_edges_from_rules()

        self.protected_edges = {}
        if preserve_planned_links:
            import networkx as nx
            forest = nx.Graph()
            for a, b in self.graph.candidate_edges:
                forest.add_edge(a, b)
                self.protected_edges[self._pair(a, b)] = (a, b)
            if forest and (not nx.is_forest(forest) or any(
                    len(component & self.roots) > 1 for component in nx.connected_components(forest))):
                raise ValueError("Preserved links must form a forest with at most one access per component")

    def _pole_records(self, records):
        config = deepcopy(self.config)
        config['net'] = {}
        config['sites'] = deepcopy(records)
        # Validate profiles, identities, flags, and coordinates before RF calls.
        poles = PlanningScenario.from_config_dict(config)
        errors = poles.validate()
        if errors:
            raise ValueError('Invalid poles: ' + '; '.join(errors))
        if self.original_sites.intersection(poles.site_nodes):
            raise ValueError('Pole IDs must not collide with network site IDs')
        prepared = {}
        for sid, site in poles.site_nodes.items():
            site.resolve_position(poles.working_crs)
            if any(d.connected for d in site.devices):
                raise ValueError('Candidate poles cannot be external accesses')
            config = poles._site_node_to_config(site)
            config['candidate'] = True
            compatible = [n for n in site.rpl_nodes() if n.extra.get('enabled', True)
                          and n.extra.get('medium', 'rf') == 'rf'
                          and n.extra.get('interface_can_relay') and n.extra.get('device_can_route')]
            prepared[sid] = (config, compatible)
        return prepared

    @staticmethod
    def _pair(a, b):
        return tuple(sorted((a, b)))

    def _remember(self, a, b, cost, **attrs):
        key = self._pair(a, b)
        self.metrics[key] = float(cost)
        self.attrs[key] = {'kind': 'rf', 'origin': 'mesh_network', **attrs}

    def _solve(self):
        scenario = PlanningScenario.from_config_dict(self.config)
        graph = GraphPlanner(scenario)
        graph.set_candidate_edges(self.metrics, attrs_by_edge=self.attrs)
        graph.run_rpl(self.metrics, protected_edges=self.protected_edges)
        self.graph = graph
        return {n['node_id']: n for n in graph.to_result_dict()['planned_nodes']}

    def _destinations(self, source, served):
        return sorted((n for n in self.graph.rpl_nodes
                       if n.node_id in served and n.rpl_relay
                       and n.extra.get('medium', 'rf') == 'rf'
                       and n.extra['site_id'] != source.extra['site_id']
                       and self.graph._compatible(source, n)
                       and hypot(source.pos_utm[0]-n.pos_utm[0], source.pos_utm[1]-n.pos_utm[1]) > 0),
                      key=lambda n: (hypot(source.pos_utm[0]-n.pos_utm[0],
                                           source.pos_utm[1]-n.pos_utm[1]), n.node_id))[:self.parent_candidates]

    def _corridor(self, source, destination):
        ax, ay = source.pos_utm
        bx, by = destination.pos_utm
        dx, dy = bx-ax, by-ay
        norm = dx*dx + dy*dy
        positions = {tuple(n.pos_utm) for n in self.graph.rpl_nodes}
        selected = []
        for sid, (record, interfaces) in self.poles.items():
            if sid in self.selected_poles:
                continue
            matching = [n for n in interfaces if self.graph._compatible(source, n)]
            if not matching:
                continue
            if len(matching) != 1:
                raise ValueError(f'{sid}: enable one compatible repeater interface')
            node = matching[0]
            x, y = node.pos_utm
            t = max(0, min(1, ((x-ax)*dx+(y-ay)*dy)/norm))
            if hypot(x-ax-t*dx, y-ay-t*dy) > self.corridor_m or (x, y) in positions:
                continue
            # Keep one interface per proposed radio; other technologies remain
            # available in the infrastructure input for other link studies.
            item = deepcopy(record)
            item['interfaces'] = [i for i in item['interfaces'] if i['interface_id'] == node.node_id]
            item['devices'] = [d for d in item['devices'] if d['device_id'] == node.extra['device_id']]
            selected.append(item)
            positions.add((x, y))
        return selected

    def _study_scenario(self, source, destination, served):
        config = deepcopy(self.config)
        selected = []
        for node in (source, destination):
            item = deepcopy(next(s for s in config['sites'] if s['site_id'] == node.extra['site_id']))
            item['interfaces'] = [i for i in item['interfaces'] if i['interface_id'] == node.node_id]
            item['devices'] = [d for d in item['devices'] if d['device_id'] == node.extra['device_id']]
            for device in item['devices']:
                device['connected'] = node.node_id == destination.node_id
                device['rank'] = served[node.node_id]['rank'] if device['connected'] else None
            selected.append(item)
        config['sites'] = selected
        config['net'] = {}
        return PlanningScenario.from_config_dict(config)

    def _snapshot(self, served):
        # Full canonical configuration is authoritative; CSV rows are provided
        # for the ordinary one-device-per-site profile workflow.
        config = deepcopy(self.config)
        edges = []
        for pair, cost in self.metrics.items():
            # RPL stores undirected pairs. Keep the supplied RF measurement direction.
            src, dst = self.protected_edges.get(pair, pair)
            edges.append(dict(src=src, dst=dst, metric=cost, **self.attrs[pair]))
        config['net'] = {'candidate_edges': edges}
        scenario = PlanningScenario.from_config_dict(config)
        try:
            rows = scenario.to_instance_records()
        except ValueError:
            rows = None
        if rows is not None:
            for row in rows:
                ids = [i.interface_id for i in scenario.site_nodes[row['site_id']].interfaces if i.enabled]
                row['served'] = all(i in served for i in ids)
                if len(ids) == 1 and ids[0] in served:
                    row['planned_rank'] = served[ids[0]]['rank']
                    row['parent'] = served[ids[0]].get('parent')
        return {'scenario': config, 'nodes': rows, 'result': self.graph.to_result_dict()}

    async def plan(self):
        """Compatibility shortcut over the explicit mesh and common stages."""
        await self.add_repeaters()
        self.build_candidate_edges()
        await self.graph.compute_edge_metrics(self.geo, bidirectional=True,
                                              assume_symmetric_features=self.assume_symmetric_features)
        self.graph.run_rpl(max_edge_metric=self.hard_limit or self.threshold, protected_edges=self.protected_edges)
        self.remove_unused_repeaters()
        return self.graph, self.to_result_dict()

    def restore_expansion(self, report):
        """Restore the last accepted graph, keeping the original backbone roots."""
        iterations = report['iterations']
        config = deepcopy(iterations[-1]['scenario'])
        selected = {s['site_id'] for s in config['sites']} - self.original_sites
        if not self.original_sites <= {s['site_id'] for s in config['sites']} or not selected <= self.poles.keys():
            raise ValueError('Invalid mesh expansion checkpoint sites')
        self.config = config
        self.selected_poles = selected
        for edge in config['net']['candidate_edges']:
            self._remember(edge['src'], edge['dst'], edge['metric'],
                           **{k: v for k, v in edge.items() if k not in {'src', 'dst', 'metric'}})
        self.construction_metrics = metric_reuse.restore(report, symmetric=self.assume_symmetric_features)
        self.steps = deepcopy(report['steps'])
        self.iterations = deepcopy(iterations)
        self.tried = set(report.get('expansion_tried', ()))

    def path_study_inputs(self, report, source_id=None):
        """Identify compatible parents in the network being inspected."""
        if report.get('path_baseline'):
            report = dict(report, iterations=[*report['iterations'], report['path_baseline']])
        self.restore_expansion(report)
        snapshot = self.iterations[-1]
        served = {row['node_id']: row for row in snapshot['result']['planned_nodes']}
        self.graph = GraphPlanner(PlanningScenario.from_config_dict(self.config))
        if source_id is None:
            return sorted(n.node_id for n in self.graph.rpl_nodes
                          if n.node_id not in self.roots and n.extra.get('medium', 'rf') == 'rf')
        source = next((n for n in self.graph.rpl_nodes if n.node_id == source_id), None)
        if source is None or source_id in self.roots or source.extra.get('medium', 'rf') != 'rf':
            raise ValueError('Select a non-backbone radio interface')
        descendants = {source_id}
        for node_id in served:
            current = node_id
            while current in served and current != source_id:
                current = served[current].get('parent')
            if current == source_id:
                descendants.add(node_id)
        parents = [n for n in self.graph.rpl_nodes if n.node_id in served.keys() - descendants
                   and n.rpl_relay and n.extra.get('medium', 'rf') == 'rf'
                   and n.extra['site_id'] != source.extra['site_id']
                   and n.pos_utm != source.pos_utm and self.graph._compatible(source, n)]
        return source, served, parents

    async def improve_path(self, report, source_id, destination_id):
        source, served, parents = self.path_study_inputs(report, source_id)
        current_parent = served.get(source_id, {}).get('parent')
        if current_parent and self._pair(source_id, current_parent) in self.protected_edges:
            raise ValueError("Cannot replace a preserved parent link")
        destination = next((n for n in parents if n.node_id == destination_id), None)
        if destination is None:
            raise ValueError('Select a compatible connected parent outside the target branch')
        poles = self._corridor(source, destination)
        planner = MeshLinkPlanner(self._study_scenario(source, destination, served),
                                  src_site=source_id, dst_site=destination_id,
                                  geo=self.geo, poles=poles, **self.link_options)
        _, result = await planner.plan()
        search = result['mesh_search']
        metric_reuse.merge_result(self.construction_metrics, result, accepted=search['meets_acceptance_limit'])
        trial = dict(destination=destination_id, destination_rank=served[destination_id]['rank'],
                     total_rank=served[destination_id]['rank'] + search['path_cost'],
                     accepted=search['meets_acceptance_limit'], result=result,
                     # Infrastructure contains internal infinity sentinels
                     # (unplanned rank/unlimited capacity), not infinite RF costs.
                     # Use the same portable representation as scenario exports.
                     repeater_sites=GraphPlanner._json_value(
                         [p for p in poles if p['site_id'] in search['repeaters']]))
        old_path = []
        current = source_id
        edges = self.iterations[-1]['result']['planned_edges']
        costs = {self._pair(e['src'], e['dst']): e['metric'] for e in edges}
        while current in served and (parent := served[current].get('parent')) is not None:
            old_path.append(dict(src=current, dst=parent, metric=costs[self._pair(current, parent)]))
            current = parent
        step = dict(step=len(self.steps)+1, source=source_id, attempts=[trial],
                    selected_destination=None, kind='improve_path', applied=False,
                    base_iteration=len(self.iterations)-1,
                    previous_path=old_path, previous_rank=served.get(source_id, {}).get('rank'),
                    settings={**self.link_options, 'corridor_m': self.corridor_m})
        self.steps.append(step)
        if not trial['accepted']:
            return step, None

        # Keep the selected forest. Remove just the target's upstream edge
        # before adding the proposed chain, including any new repeaters.
        old_parent = served.get(source_id, {}).get('parent')
        self.metrics, previous_attrs = {}, self.attrs
        self.attrs = {}
        for edge in edges:
            a, b = edge['src'], edge['dst']
            key = self._pair(a, b)
            if set(key) != {source_id, old_parent}:
                self._remember(a, b, edge['metric'], **previous_attrs.get(key, {}))
        for pole in poles:
            if pole['site_id'] in search['repeaters']:
                self.config['sites'].append(dict(pole, candidate=False))
                self.selected_poles.add(pole['site_id'])
        for edge in result['planned_edges']:
            self._remember(edge['src'], edge['dst'], edge['metric'])
        self.config.setdefault('net', {})['candidate_edges'] = [
            dict(src=a, dst=b, metric=cost, **self.attrs[(a, b)])
            for (a, b), cost in self.metrics.items()]
        updated = self._solve()
        if source_id not in updated or any(
            updated.get(i, {}).get('parent') != row.get('parent')
            for i, row in served.items() if i != source_id
        ) or not served.keys() <= updated.keys():
            raise RuntimeError('Proposed path would change other selected connections')
        step.update(applied=True, selected_destination=destination_id,
                    applied_iteration=len(self.iterations))
        self.iterations.append(self._snapshot(updated))
        self.tried.clear()
        self.repeaters_added = True
        self.expanded_scenario = self.graph.scenario
        self.expansion_fingerprint = report.get('expansion_fingerprint')
        self.expansion_scenario_fingerprint = report.get('expansion_scenario_fingerprint')
        if self.expansion_fingerprint:
            self.expansion_status = 'paused' if self.required - updated.keys() else 'complete'
        return step, self.to_result_dict()

    async def add_repeaters(self, *, progress=None, max_rounds=None, defer_fallback=False, fallback_only=False):
        """Only the progressive repeater-addition loop; no final candidates."""
        if self.repeaters_added:
            raise RuntimeError('Create a new MeshPlanner to repeat repeater addition')

        def report(stage, served, **details):
            if progress is not None:
                connected = len(self.required.intersection(served))
                progress({**dict(stage=stage, required=len(self.required),
                                 connected=connected, pending=len(self.required)-connected,
                                 repeaters=len(self.selected_poles), steps=len(self.steps),
                                 source=None, destination=None, attempt=None, attempts=None),
                          **details})

        if not self.iterations:
            report('initial_links', self.roots)
            await self.graph.compute_edge_metrics(self.geo, list(self.graph.candidate_edges), bidirectional=True,
                                                  assume_symmetric_features=self.assume_symmetric_features)
            for (a, b), cost in self.graph.edge_metrics.items():
                if self.graph._edge_attrs(a,b).get('kind') != 'internal':
                    row = metric_reuse.record(self.graph,a,b,cost,symmetric=self.assume_symmetric_features,accepted=cost<=self.threshold,source=getattr(self.geo,'pool_options',{}).get('base_url'))
                    if row is not None:
                        metric_reuse.merge(self.construction_metrics,[row])
                attrs = self.graph._edge_attrs(a, b)
                if self._pair(a, b) in self.protected_edges or attrs.get('kind') == 'internal' or cost <= self.threshold:
                    self._remember(a, b, cost, **{k: v for k, v in attrs.items() if k != 'metric'})
        removed_weak = False
        if not fallback_only:
            # Revisit weak connections on a new search, not only disconnected nodes.
            before = len(self.metrics)
            self.metrics = {pair: cost for pair, cost in self.metrics.items()
                            if pair in self.protected_edges or self.attrs[pair].get('kind') == 'internal' or cost <= self.threshold}
            removed_weak = before != len(self.metrics)
        served = self._solve()
        if not self.iterations or removed_weak:
            self.iterations.append(self._snapshot(served))
        report('selecting_node', served)
        first_step = len(self.steps)
        while True:
            choices = []
            for source in self.graph.rpl_nodes:
                if source.node_id not in self.required or source.node_id in served or source.node_id in self.tried:
                    continue
                destinations = self._destinations(source, served) if source.extra.get('medium', 'rf') == 'rf' else []
                if destinations:
                    first = destinations[0]
                    choices.append((hypot(source.pos_utm[0]-first.pos_utm[0], source.pos_utm[1]-first.pos_utm[1]),
                                    source.node_id, source, destinations))
            if not choices:
                break
            if max_rounds is not None and len(self.steps) - first_step >= max_rounds:
                self.expansion_status = 'paused'
                return self.to_result_dict()
            _, _, source, destinations = min(choices, key=lambda row: row[:2])
            trials = []
            for index, destination in enumerate([] if fallback_only else destinations, 1):
                report('link_study', served, source=source.node_id,
                       destination=destination.node_id, attempt=index, attempts=len(destinations))
                poles = self._corridor(source, destination)
                study = MeshLinkPlanner(self._study_scenario(source, destination, served),
                                        src_site=source.node_id, dst_site=destination.node_id,
                                        geo=self.geo, poles=poles, **self.link_options)
                _, result = await study.plan()
                search = result['mesh_search']
                metric_reuse.merge_result(self.construction_metrics, result)
                trials.append({'destination': destination.node_id,
                               'destination_rank': served[destination.node_id]['rank'],
                               'total_rank': served[destination.node_id]['rank'] + search['path_cost'],
                               'accepted': search['meets_segment_threshold'], 'result': result,
                               'repeater_sites': [p for p in poles if p['site_id'] in search['repeaters']]})
            if fallback_only:
                # Reuse studies from every retry profile; never discard a better
                # earlier path just because a later search failed.
                for previous in self.steps:
                    if previous['source'] == source.node_id and previous.get('kind') != 'fallback_acceptance':
                        for trial in previous['attempts']:
                            search = trial['result']['mesh_search']
                            costs = [edge['metric'] for edge in trial['result']['planned_edges']]
                            if trial['destination'] in served and costs and all(
                                isfinite(v) and 1 <= v <= (self.hard_limit or self.threshold) for v in costs):
                                candidate = deepcopy(trial)
                                candidate['result']['mesh_search']['meets_segment_threshold'] = all(
                                    value <= self.threshold for value in costs)
                                trials.append({**candidate, 'accepted': True,
                                    'total_rank': served[trial['destination']]['rank'] + search['path_cost']})
            feasible = [t for t in trials if t['accepted'] or (
                not defer_fallback and self.hard_limit is not None and
                t['result']['mesh_search']['meets_acceptance_limit'])]
            winner = min(feasible, key=lambda t: (not t['result']['mesh_search']['meets_segment_threshold'],
                                                  t['total_rank'], len(t['result']['mesh_search']['repeaters']),
                                                  t['destination'])) if feasible else None
            step = {'step': len(self.steps)+1, 'source': source.node_id, 'attempts': trials,
                    'kind': 'fallback_acceptance' if fallback_only else 'target_search',
                    'base_iteration': len(self.iterations)-1,
                    'applied_iteration': len(self.iterations) if winner else None,
                    'settings': {**self.link_options, 'corridor_m': self.corridor_m,
                                 'parent_candidates': self.parent_candidates},
                    'selected_destination': winner['destination'] if winner else None}
            self.steps.append(step)
            if winner is None:
                self.tried.add(source.node_id)
                report('selecting_node', served)
                continue
            result = winner['result']
            metric_reuse.merge_result(self.construction_metrics, result, accepted=True)
            for proposed in winner['repeater_sites']:
                item = deepcopy(proposed)
                item['candidate'] = False
                if item['site_id'] not in {site['site_id'] for site in self.config['sites']}:
                    self.config['sites'].append(item)
                self.selected_poles.add(item['site_id'])
            for edge in result['planned_edges']:
                self._remember(edge['src'], edge['dst'], edge['metric'])
            served = self._solve()
            self.iterations.append(self._snapshot(served))
            report('selecting_node', served)
            # A new relay may make a previously unsuccessful terminal viable.
            self.tried.clear()
        # Keep only original fixed flags/ranks. Temporary reachability belongs
        # to the construction snapshots, not to the final solver's roots.
        report('finalizing', served)
        config = self._snapshot(served)['scenario']
        internal = [deepcopy(r) for r in self.scenario.connectivity_rules.values()
                    if r.get('kind', 'rf') == 'internal']
        rf = [deepcopy(r) for r in self.scenario.connectivity_rules.values()
              if r.get('kind', 'rf') == 'rf']
        if not rf and not self.preserve_planned_links:
            techs = sorted({n.extra['tech'] for n in self.graph.rpl_nodes
                            if n.extra.get('medium', 'rf') == 'rf'})
            rf = [dict(kind='rf', tech=t, source='any', destination='any', degree=self.final_degree)
                  for t in techs]
        config['net']['connectivity'] = internal + rf
        self.expanded_scenario = PlanningScenario.from_config_dict(config)
        try:
            self.expanded_nodes = self.expanded_scenario.to_instance_records()
        except ValueError:
            self.expanded_nodes = None
        self.graph = GraphPlanner(self.expanded_scenario)
        self.repeaters_added = True
        if max_rounds is not None:
            self.expansion_status = 'stalled' if self.required - served.keys() else 'complete'
        return self.to_result_dict()

    def build_candidate_edges(self, *, preserve_existing=True):
        """Delegate candidate generation, with no RF or repeater search."""
        if self.expansion_status == 'paused':
            raise RuntimeError('Expansion is paused; rerun add_repeaters before building final candidates')
        if not self.repeaters_added:
            raise RuntimeError('Call add_repeaters before building mesh candidates')
        if self.preserve_planned_links and not preserve_existing:
            raise ValueError("Preservation requires preserve_existing=True")
        if self.preserve_planned_links:
            # Start from accepted chains, never from speculative search offers.
            # Older checkpoints omitted the input rules from their snapshot.
            # Cold checkpoints hold candidates separately from the scenario.
            base = self.graph.scenario if self.pruned else self.expanded_scenario
            config = base.to_config_dict(include_sites=True)
            net = config.setdefault('net', {})
            net['connectivity'] = deepcopy(list(self.scenario.connectivity_rules.values()))
            if self.pruned:
                net['candidate_edges'] = [dict(src=a, dst=b, **self.graph._edge_attrs(a, b))
                                          for a, b in self.graph.candidate_edges]
            self.graph = GraphPlanner(PlanningScenario.from_config_dict(config))
        elif preserve_existing:
            # Execution checkpoints store candidates separately from scenario
            # inputs. Recover accepted construction offers after cold reopen too.
            config = self.graph.scenario.to_config_dict(include_sites=True)
            explicit = config.setdefault('net', {}).setdefault('candidate_edges', [])
            existing = {self._pair(e['src'],e['dst']) for e in explicit}
            nodes = {n.node_id:n for n in self.graph.rpl_nodes}
            for row in self.construction_metrics.values():
                a,b = row['src'],row['dst']
                if (row.get('accepted') and a in nodes and b in nodes
                        and self._pair(a,b) not in existing
                        and self.graph._compatible(nodes[a],nodes[b])
                        and metric_reuse.identity(self.graph,a,b) == row['identity']):
                    explicit.append({'src':a, 'dst':b, 'kind':'rf', 'tech':nodes[a].extra['tech']})
                    existing.add(self._pair(a,b))
            self.graph = GraphPlanner(PlanningScenario.from_config_dict(config))
        else:
            self.graph = GraphPlanner(self.graph.scenario)
        self.graph.build_candidate_edges_from_rules(preserve_existing=preserve_existing)
        if self.protected_edges and not self.protected_edges.keys() <= {
                self._pair(*e) for e in self.graph.candidate_edges}:
            raise ValueError("Expanded network is missing preserved links")
        self.result = None
        self.pruned = False
        self.candidates_built = True
        return self.graph

    def load_expanded_network(self, report):
        """Restore the input to final planning without running repeater search."""
        if report.get('expansion_status') == 'paused':
            raise ValueError('Finish the expansion before loading it for final planning')
        if not report.get('expanded_scenario') or not report.get('iterations'):
            raise ValueError('The project has no saved expanded mesh network')
        expanded = PlanningScenario.from_config_dict(report['expanded_scenario'])
        graph = GraphPlanner(expanded)
        interfaces = {n.node_id for n in graph.rpl_nodes}
        roots = {n.node_id for n in graph.rpl_nodes if n.connected}
        if not self.required <= interfaces or roots != self.roots:
            raise ValueError('The saved expanded mesh does not match the project radios and accesses')
        self.expanded_scenario = expanded
        self.expanded_nodes = report.get('expanded_nodes')
        self.graph = graph
        self.selected_poles = set(expanded.site_nodes) - self.original_sites
        self.construction_metrics = metric_reuse.restore(report, symmetric=self.assume_symmetric_features)
        self.steps = deepcopy(report['steps'])
        self.iterations = deepcopy(report['iterations'])
        self.tried = set(report.get('expansion_tried', ()))
        self.expansion_status = report.get('expansion_status')
        self.expansion_fingerprint = report.get('expansion_fingerprint')
        self.expansion_scenario_fingerprint = report.get('expansion_scenario_fingerprint')
        self.repeaters_added = True
        return self.to_result_dict()

    def _used_repeaters(self):
        rows = {n['node_id']: n for n in self.graph.to_result_dict()['planned_nodes']}
        used = set()
        pending = list(self.required)
        while pending:
            iid = pending.pop()
            if iid in rows and iid not in used:
                used.add(iid)
                pending.extend(rows[iid]['alternate_parents'])
                if rows[iid]['parent'] is not None:
                    pending.append(rows[iid]['parent'])
        return {n.extra['site_id'] for n in self.graph.rpl_nodes
                if n.node_id in used and n.extra['site_id'] in self.selected_poles}

    def remove_unused_repeaters(self):
        """Prune optional radios after the common solve; never add equipment."""
        if self.graph.rpl is None:
            raise RuntimeError('Solve the network before removing unused repeaters')
        used = self._used_repeaters()
        config = self.graph.scenario.to_config_dict(include_sites=True)
        removed = self.selected_poles-used
        config['sites'] = [s for s in config['sites'] if s['site_id'] not in removed]
        retained = {i['interface_id'] for s in config['sites'] for i in s['interfaces']}
        costs = {k: v for k, v in self.graph.edge_metrics.items() if set(k) <= retained}
        attrs = {k: dict(self.graph._edge_attrs(*k)) for k in costs}
        config.setdefault('net', {})['candidate_edges'] = [dict(src=a, dst=b, **attrs[(a, b)]) for a, b in costs]
        graph = GraphPlanner(PlanningScenario.from_config_dict(config))
        graph.set_candidate_edges(costs, attrs_by_edge=attrs)
        graph.edge_metrics = costs
        graph.edge_features = {k: v for k, v in self.graph.edge_features.items() if k in costs}
        graph.run_rpl(max_edge_metric=self.graph.last_max_edge_metric, protected_edges=self.protected_edges,
                      parent_set_size=self.graph.last_parent_set_size)
        self.graph = graph
        self.pruned = True
        return self.to_result_dict()

    def quality_status(self, result):
        """Classify connectivity separately from the per-segment quality target."""
        nodes = {row['node_id']: row for row in result['planned_nodes']}
        weak = [dict(edge) for edge in result['planned_edges']
                if edge['metric'] > self.threshold]
        weak_pairs = {self._pair(edge['src'], edge['dst']) for edge in weak}
        affected = set()
        for iid in self.required & nodes.keys():
            current, seen = iid, set()
            while current in nodes and current not in seen:
                seen.add(current)
                parent = nodes[current].get('parent')
                if parent is None:
                    break
                if self._pair(current, parent) in weak_pairs:
                    affected.add(iid)
                    break
                current = parent
        return {'target': self.threshold, 'hard_limit': self.hard_limit,
                'needs_improvement': sorted(affected), 'segments_above_target': weak,
                'disconnected': sorted(self.required - nodes.keys())}

    def to_result_dict(self, *, include_features=False):
        """Describe the current phase and keep construction evidence separate."""
        result = self.graph.to_result_dict(include_features=include_features)
        solved = self.graph.rpl is not None
        served = {n['node_id']: n for n in result['planned_nodes']}
        current = self.graph.scenario.to_config_dict(include_sites=True)
        current['net'] = {'candidate_edges': [dict(src=a, dst=b, **self.graph._edge_attrs(a, b))
                                             for a, b in self.graph.candidate_edges],
                          'connectivity': list(self.graph.connectivity_rules.values())}
        try:
            rows = self.graph.scenario.to_instance_records()
        except ValueError:
            rows = None
        if rows is not None:
            for row in rows:
                ids = [i.interface_id for i in self.graph.scenario.site_nodes[row['site_id']].interfaces if i.enabled]
                row['served'] = solved and all(i in served for i in ids)
                if len(ids) == 1 and ids[0] in served:
                    row['planned_rank'] = served[ids[0]]['rank']
                    row['parent'] = served[ids[0]].get('parent')
        used = self._used_repeaters() if solved else set()
        present = set(self.graph.nodes)
        result['mesh_network'] = {
            'phase': ('expanding' if self.expansion_status == 'paused' else
                      ('pruned' if self.pruned else 'solved') if solved else
                      'metrics_computed' if self.graph.edge_metrics else
                      'candidates_built' if self.candidates_built else 'repeaters_added'),
            'parent_candidates': self.parent_candidates, 'corridor_m': self.corridor_m,
            'final_degree': self.final_degree, 'segment_threshold': self.threshold,
            'hard_limit': self.hard_limit,
            'quality': self.quality_status(result if solved else (self.iterations[-1]['result'] if self.iterations else result)),
            'cost_policy': 'maximum_of_both_directions',
            'assume_symmetric_features': self.assume_symmetric_features,
            'fixed_interfaces': sorted(self.roots), 'required_interfaces': sorted(self.required),
            'unserved_interfaces': sorted(self.required-set(served)) if solved else None,
            'selected_repeaters': sorted(self.selected_poles), 'used_repeaters': sorted(used) if solved else None,
            'removed_repeaters': sorted(self.selected_poles-present),
            'steps': self.steps, 'iterations': self.iterations,
            'construction_metrics': list(self.construction_metrics.values()),
            'expanded_scenario': self.expanded_scenario.to_config_dict() if self.expanded_scenario else
                (None if self.expansion_status == 'paused' else current),
            'expanded_nodes': getattr(self, 'expanded_nodes', None),
            'solution_scenario': current if solved and self.expansion_status != 'paused' else None,
            'solution_nodes': rows if solved and self.expansion_status != 'paused' else None,
        }
        if self.expansion_status is not None:
            expansion_served = {n['node_id'] for n in self.iterations[-1]['result']['planned_nodes']}
            result['mesh_network'].update(expansion_status=self.expansion_status,
                                          expansion_fingerprint=self.expansion_fingerprint,
                                          expansion_scenario_fingerprint=self.expansion_scenario_fingerprint,
                                          expansion_pending=sorted(self.required - expansion_served),
                                          expansion_tried=sorted(self.tried))
        self.result = GraphPlanner._json_value(result)
        return self.result
