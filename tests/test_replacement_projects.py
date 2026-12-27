import csv
from copy import deepcopy
import json
from pathlib import Path
import shutil

import pytest
import tomlkit

from cisei_planning_sdk_v2.authoring import prepare_derived_project, prepare_replacement_project, read_replacement_recipe, ReplacementSetError
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'plugins/cisei-project-assistant/skills/cisei-create-project/assets/templates'


@pytest.fixture
def set_study(tmp_path):
    source = tmp_path / 'original'
    shutil.copytree(ASSETS / 'lte', source)
    recipe = tmp_path / 'extension.toml'
    base = tomlkit.parse((ASSETS / 'hybrid/phase2/extension.toml').read_text()).unwrap()
    base['devices']['wisun_router']['mount_height_m'] = 9.0
    base['devices']['lte_wisun_gateway']['mount_height_m'] = 12.0
    selection = tomlkit.parse((ROOT / 'client_sdk_v2/examples/replacement_sets.toml').read_text()).unwrap()
    base['views'] = selection['views']
    base['sets'] = selection['sets']
    base['replacement'] = selection['replacement']
    recipe.write_text(tomlkit.dumps(base))
    (tmp_path / 'metrics').mkdir()
    shutil.copyfile(ASSETS / 'hybrid/phase2/metrics/wisun_link_margin.toml', tmp_path / 'metrics/wisun_link_margin.toml')
    config = tomlkit.parse((source / 'scenario.toml').read_text()).unwrap()
    rows = list(csv.DictReader((source / 'nodes.csv').open()))
    nodes = [{'node_id': r['site_id'] + ':d0:i0', 'site_id': r['site_id']} for r in rows]
    planned = [dict(n, rank=rank) for n, rank in zip(nodes, (0., 1., 5., None))]
    planned[1]['parent'] = nodes[0]['node_id']
    planned[2]['parent'] = nodes[0]['node_id']
    saved = {'project_run': {'planner': 'cell'}, 'rpl_nodes': nodes, 'planned_nodes': planned, 'planned_edges': [
        {'src': nodes[1]['node_id'], 'dst': nodes[0]['node_id'], 'metric': 1.},
        {'src': nodes[2]['node_id'], 'dst': nodes[0]['node_id'], 'metric': 5.},
    ]}
    (source / 'result.json').write_text(json.dumps(saved))
    from cisei_lib.project_io import build_scenario
    build_scenario(source)
    return source, recipe, saved


def test_toml_to_project_resets_equipment_settings_and_preserves_original(set_study, tmp_path):
    source, recipe, saved = set_study
    config = tomlkit.parse((source / 'scenario.toml').read_text())
    config['files']['antenna_placements'] = 'placements.toml'
    config['overrides'] = {'interfaces': {'demo_client_a:d0:i0': {'enabled': True}}}
    (source / 'scenario.toml').write_text(tomlkit.dumps(config))
    (source / 'placements.toml').write_text('[placements."demo_client_a:d0:i0"]\nazimuth_deg = 85\nmount_height_m = 99\n[placements."demo_tower:d0:i0"]\nazimuth_deg = 90\n')
    from cisei_lib.project_io import build_scenario
    build_scenario(source)
    before = {p.relative_to(source).as_posix(): p.read_bytes() for p in source.rglob('*') if p.is_file()}
    destination = tmp_path / 'derived'
    report = prepare_derived_project(source, destination, recipe=recipe)
    assert report['changed_count'] == 3
    derived = tomlkit.parse((destination / 'scenario.toml').read_text()).unwrap()
    rows = {s['site_id']: s['devices'][0] for s in derived['sites']}
    assert rows['demo_client_a']['device_profile'] == 'lte_wisun_gateway'
    assert rows['demo_client_b']['device_profile'] == rows['demo_client_c']['device_profile'] == 'wisun_router'
    assert rows['demo_client_a']['mount_height_m'] == 12
    assert rows['demo_tower']['mount_height_m'] == 30
    assert sum(r['connected'] for r in rows.values()) == 1
    assert 'views' not in derived
    assert 'replacement' not in derived and not derived['overrides']['interfaces']
    assert not (destination / 'placements.toml').exists()
    assert not (destination / 'nodes.csv').exists()
    archived = json.loads((destination / 'source_network.json').read_text())
    assert archived['result'] == saved
    assert before == {p.relative_to(source).as_posix(): p.read_bytes() for p in source.rglob('*') if p.is_file()}
    (destination / 'result.json').write_text('{"sentinel":true}')
    with pytest.raises(ReplacementSetError, match='Destination already contains'):
        prepare_derived_project(source, destination, recipe=recipe)
    assert json.loads((destination / 'result.json').read_text()) == {'sentinel': True}
    # Server validation/build remains separate, and confirms profile height wins.
    from cisei_lib.project_io import build_scenario
    compiled = json.loads(build_scenario(destination).read_text())
    sites = {s['site_id']: s for s in compiled['sites']}
    assert sites['demo_client_a']['devices'][0]['mount_height_m'] == 12


def test_recipe_only_destination_and_changed_study_requires_explicit_reapply(set_study, tmp_path):
    source, recipe, _ = set_study
    destination = tmp_path / 'phase2'; destination.mkdir()
    shutil.copyfile(recipe, destination / 'extension.toml')
    shutil.copytree(tmp_path / 'metrics', destination / 'metrics')
    recipe = destination / 'extension.toml'
    report = prepare_replacement_project(source, destination, recipe=recipe)
    (destination / 'result.json').write_text('{}')
    recipe.write_text(recipe.read_text().replace('metric > 3.5', 'metric > 10.0'))
    original_output = (destination / 'scenario.toml').read_bytes()
    with pytest.raises(ReplacementSetError, match='Destination already contains'):
        prepare_replacement_project(source, destination, recipe=recipe)
    assert (destination / 'scenario.toml').read_bytes() == original_output
    reapplied = prepare_replacement_project(source, destination, recipe=recipe, reapply=True)
    backup = destination / reapplied['previous_project_backup']
    assert (backup / 'inputs/scenario.toml').read_bytes() == original_output
    assert (backup / 'generated/result.json').is_file()


@pytest.mark.parametrize('problem', ['forward_set', 'count', 'unknown_equipment', 'invalid_parent', 'wrong_inventory'])
def test_invalid_selection_or_evidence_never_publishes(set_study, tmp_path, problem):
    source, recipe, saved = set_study
    document = tomlkit.parse(recipe.read_text()).unwrap()
    if problem == 'forward_set':
        document['sets']['poor_preferred_link']['select'] = 'SELECT device_id FROM later'
    elif problem == 'count':
        document['replacement'][0]['count'] = 2
    elif problem == 'unknown_equipment':
        document['sets']['poor_preferred_link']['select'] = "SELECT 'unknown:d0' AS device_id"
    elif problem == 'invalid_parent':
        saved['planned_nodes'][0]['parent'] = 'unknown-interface'
    elif problem == 'wrong_inventory':
        saved['rpl_nodes'][0]['node_id'] = 'another:d0:i0'
    recipe.write_text(tomlkit.dumps(document))
    with pytest.raises(ReplacementSetError):
        prepare_replacement_project(source, tmp_path / 'rejected', recipe=recipe, result=saved)
    assert not (tmp_path / 'rejected').exists()


def test_secondary_links_do_not_change_preferred_link_selection(set_study, tmp_path):
    source, recipe, saved = set_study
    saved['planned_nodes'][1]['alternate_parents'] = ['demo_client_c:d0:i0']
    saved['planned_edges'].append({'src': 'demo_client_a:d0:i0', 'dst': 'demo_client_c:d0:i0', 'metric': 99.})
    report = prepare_replacement_project(source, tmp_path / 'derived', recipe=recipe, result=saved)
    assert next(a for a in report['assignments'] if a['id'] == 'demo_client_a:d0')['replace_with'] == 'lte_wisun_gateway'


def test_two_phase_sdk_flow_compiles_new_toml_and_solves(runtime_session, tmp_path):
    _, api, runtime = runtime_session
    sdk = sdk_for(tmp_path / 'client', api)
    one = sdk.workspace / 'projects/original'
    shutil.copytree(ASSETS / 'lte', one)
    phase1 = sdk.open_project(one); phase1.sync()
    assert phase1.validate()['valid'] and phase1.build()['valid'] and phase1.activate()['valid']
    assert phase1.cell.build_candidate_edges(limit_m=2000, degree=3)['valid']
    class Geo:
        async def get_features(self, tx, rx, **kw):
            return {'fspl': 150. if abs(rx[1] + 49.185) < 0.00001 else 90., 'delta_diffra': 0., 'dist_m': 1000.}
    async def pool(**kw): return Geo()
    runtime.get_geo_pool = pool
    assert phase1.cell.compute_metrics(geo_base_url='http://fake-features', feature_group='terrain_propagation')['complete']
    assert phase1.cell.solve()['valid']
    phase1.close()
    two = sdk.workspace / 'projects/derived'; two.mkdir()
    document = tomlkit.parse((ASSETS / 'hybrid/phase2/extension.toml').read_text()).unwrap()
    for name in ('wisun_router', 'lte_wisun_gateway'):
        document['devices'][name]['mount_height_m'] = 7.0
    selection = tomlkit.parse((ROOT / 'client_sdk_v2/examples/replacement_sets.toml').read_text()).unwrap()
    document['views'] = selection['views']
    document['sets'] = selection['sets']
    document['replacement'] = selection['replacement']
    recipe = two / 'extension.toml'; recipe.write_text(tomlkit.dumps(document))
    shutil.copytree(ASSETS / 'hybrid/phase2/metrics', two / 'metrics')
    assert prepare_derived_project(one, two, recipe=recipe)['changed_count'] == 3
    phase2 = sdk.open_project(two); phase2.sync()
    assert phase2.validate()['valid'] and phase2.build()['valid'] and phase2.activate()['valid']
    assert phase2.graph.build_candidate_edges()['valid']
    metrics = phase2.graph.compute_metrics(geo_base_url='http://fake-features', feature_group='terrain_propagation')
    assert metrics['valid'], metrics
    assert metrics['complete']
    assert phase2.graph.solve()['valid']
    result = json.loads((two / 'result.json').read_text())
    assert {n['site_id'] for n in result['planned_nodes'] if n['rank'] is not None} == {
        'demo_tower', 'demo_client_a', 'demo_client_b', 'demo_client_c'}


def test_reader_rejects_non_table_sections(set_study):
    _, recipe, _ = set_study
    document = tomlkit.parse(recipe.read_text()).unwrap()
    document['net'] = []
    recipe.write_text(tomlkit.dumps(document))
    with pytest.raises(ReplacementSetError, match='net must be a table'):
        read_replacement_recipe(recipe)


def test_publication_failure_removes_new_files_and_preserves_recipe(set_study, tmp_path, monkeypatch):
    from cisei_planning_sdk_v2.authoring import replacement_projects as module
    source, recipe, _ = set_study
    destination = tmp_path / 'destination'; destination.mkdir()
    shutil.copyfile(recipe, destination / 'extension.toml')
    shutil.copytree(tmp_path / 'metrics', destination / 'metrics')
    before = {p.relative_to(destination).as_posix(): p.read_bytes() for p in destination.rglob('*') if p.is_file()}
    link = module.os.link
    calls = []
    def fail_second(a, b):
        calls.append(b)
        if len(calls) == 2:
            raise OSError('simulated publication failure')
        return link(a, b)
    monkeypatch.setattr(module.os, 'link', fail_second)
    with pytest.raises(OSError, match='simulated publication failure'):
        prepare_replacement_project(source, destination, recipe=destination / 'extension.toml')
    assert before == {p.relative_to(destination).as_posix(): p.read_bytes() for p in destination.rglob('*') if p.is_file()}
