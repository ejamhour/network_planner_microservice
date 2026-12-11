#!/usr/bin/env python3
"""Verify the exported plugin and solve its templates with deterministic features.

Run in the Network service development environment. Uses only temporary
extracted studies, never the user's examples or live Features service.
"""
import argparse
import asyncio
import ast
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'client_sdk_v2/src')]

import tomlkit
import yaml
from cisei_lib.project_io import build_scenario, load_compiled_scenario, validate_inputs
from cisei_lib.planners.cell.cell_planner import CellPlanner
from cisei_lib.planners.graph.graph_planner import GraphPlanner
from cisei_planning_sdk_v2.authoring import prepare_derived_project


class SyntheticFeatures:
    async def get_features(self, *args, **kwargs):
        return {'fspl': 90.0, 'delta_diffra': 0.0, 'dist_m': 1000.0}


def solve(folder, planner):
    assert validate_inputs(folder)['valid']
    graph_scenario = load_compiled_scenario(build_scenario(folder))
    if planner == 'cell':
        cell = CellPlanner(graph_scenario, primary_tech='lte')
        cell.build_primary_candidates(sector_aware=True, limit_m=2000, degree=3)
        graph = cell.graph
    else:
        graph = GraphPlanner(graph_scenario)
        graph.build_candidate_edges_from_rules(preserve_existing=False)
    assert graph.candidate_edges, folder
    asyncio.run(graph.compute_edge_metrics(SyntheticFeatures()))
    assert len(graph.edge_metrics) == len(graph.candidate_edges)
    graph.run_rpl(parent_set_size=2)
    result = graph.to_result_dict()
    (folder / 'result.json').write_text(json.dumps(result, allow_nan=False))
    return result, len(graph.candidate_edges)


def verify(archive_path):
    with TemporaryDirectory(prefix='cisei-plugin-check-') as temporary:
        work = Path(temporary)
        with ZipFile(archive_path) as archive:
            assert archive.testzip() is None
            for name in archive.namelist():
                relative = Path(name)
                assert not relative.is_absolute() and '..' not in relative.parts
            archive.extractall(work)
        roots = list(work.iterdir())
        assert len(roots) == 1 and roots[0].is_dir()
        plugin = roots[0]
        manifest = json.loads((plugin / 'plugin.json').read_text())
        assert manifest['name'] == plugin.name == 'cisei-project-assistant'
        assert manifest['$schema'] == 'https://agent-plugins.org/schemas/1.0.0/plugin.schema.json'
        assert len(manifest['extensions']['com.openai']['interface']['shortDescription']) <= 30
        provenance = json.loads((plugin / 'provenance.json').read_text())
        inventory = {item['path']: item for item in provenance['files']}
        actual = {p.relative_to(plugin).as_posix() for p in plugin.rglob('*') if p.is_file()}
        assert actual == set(inventory) | {'provenance.json'}
        for name, item in inventory.items():
            data = (plugin / name).read_bytes()
            assert len(data) == item['size'] and sha256(data).hexdigest() == item['sha256']
        for skill in plugin.glob('skills/*/SKILL.md'):
            front = yaml.safe_load(skill.read_text().split('---', 2)[1])
            assert front['name'] == skill.parent.name
            assert isinstance(front['description'], str) and front['description'].strip()
        for path in plugin.rglob('*.md'):
            for name in re.findall(r'\]\(([^)]+)\)', path.read_text()):
                if re.match(r'[A-Za-z]+:', name) or name.startswith('#'):
                    continue
                target = (path.parent / name.split('#')[0]).resolve()
                assert target.is_relative_to(plugin) and target.exists(), (path, name)
        skill = plugin / 'skills/cisei-create-project'
        for document in ('references/workflow.md',):
            for body in re.findall(r'```python\n(.*?)```', (skill / document).read_text(), re.S):
                ast.parse(body)
        templates = skill / 'assets/templates'
        lte, lte_edges = solve(templates / 'lte', 'cell')
        assert lte_edges == 2, 'The farther client must remain outside the LTE cap'
        finite_lte = {n['site_id'] for n in lte['planned_nodes'] if isinstance(n.get('rank'), (float, int))}
        assert 'demo_client_c' not in finite_lte
        wisun, wisun_edges = solve(templates / 'wisun', 'graph')
        assert {n['site_id'] for n in wisun['planned_nodes'] if isinstance(n.get('rank'), (float, int))} == {
            'demo_gateway', 'demo_router_a', 'demo_router_b', 'demo_leaf'}
        phase1, phase1_edges = solve(templates / 'hybrid/phase1', 'cell')
        source = templates / 'hybrid/phase1'
        before = {p.relative_to(source).as_posix(): p.read_bytes() for p in source.rglob('*') if p.is_file()}
        destination = templates / 'hybrid/phase2'
        report = prepare_derived_project(source, destination, recipe=destination / 'extension.toml')
        assert report['changed_count'] == 3
        rows = {row['site_id']: row for row in csv.DictReader((destination / 'nodes.csv').open())}
        assert rows['demo_client_a']['device_profile'] == 'lte_wisun_gateway'
        assert rows['demo_client_b']['device_profile'] == 'lte_wisun_gateway'
        assert rows['demo_client_c']['device_profile'] == 'wisun_router'
        assert sum(row['connected'].lower() == 'true' for row in rows.values()) == 1
        hybrid, hybrid_edges = solve(destination, 'graph')
        assert {n['site_id'] for n in hybrid['planned_nodes'] if isinstance(n.get('rank'), (float, int))} == {
            'demo_tower', 'demo_client_a', 'demo_client_b', 'demo_client_c'}
        assert before == {p.relative_to(source).as_posix(): p.read_bytes() for p in source.rglob('*') if p.is_file()}
        print(json.dumps({'package_files': len(actual), 'archive_hashes_and_local_links': 'passed',
                          'lte_candidates': lte_edges, 'wisun_candidates': wisun_edges,
                          'hybrid_phase1_candidates': phase1_edges, 'hybrid_phase2_candidates': hybrid_edges,
                          'hybrid_replacements': report['changed_count'], 'source_study_preserved': True,
                          'features': 'deterministic synthetic values; no live RF/coverage validation'}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    verify(parser.parse_args().archive.resolve())
