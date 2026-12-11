from copy import deepcopy
import json

import pytest
import tomlkit

from cisei_planning_sdk_v2.authoring import read_existing_network, prepare_derived_project, ReplacementSetError


def network():
    scenario = {
        'scenario': {'working_crs': 'EPSG:31982'},
        'antennas': {'omni': {'kind': 'omni', 'gain_dbi': 3}},
        'interfaces': {'radio': {'tech': 'wisun', 'freq_mhz': 915, 'tx_power_dbm': 23, 'antenna_id': 'omni'}},
        'devices': {'field': {'interfaces': ['radio']}},
        'sites': [{'site_id': 'shared-site', 'lat': -25.4, 'lon': -49.2, 'description': 'original location',
                   'devices': [
                       {'device_id': 'rack-root', 'device_profile': 'field', 'connected': True, 'rank': 0, 'mount_height_m': 30},
                       {'device_id': 'rack-leaf', 'device_profile': 'field', 'connected': False, 'rank': None, 'mount_height_m': 7, 'asset_tag': 'original-asset'}],
                   'interfaces': [
                       {'interface_id': 'radio-north', 'device_id': 'rack-root', 'interface_profile': 'radio', 'tech': 'wisun', 'freq_mhz': 915, 'tx_power_dbm': 23, 'antenna_id': 'omni'},
                       {'interface_id': 'radio-south', 'device_id': 'rack-leaf', 'interface_profile': 'radio', 'tech': 'wisun', 'freq_mhz': 915, 'tx_power_dbm': 23, 'antenna_id': 'omni'}]}],
        'net': {'candidate_edges': [{'src': 'radio-north', 'dst': 'radio-south'}]},
    }
    result = {'topology_origin': 'installed', 'planned_nodes': [
        {'node_id': 'radio-north', 'parent': None, 'rank': None},
        {'node_id': 'radio-south', 'parent': 'radio-north', 'rank': None}],
        'planned_edges': [{'src': 'radio-south', 'dst': 'radio-north'}]}
    return {'scenario': scenario, 'result': result}


def recipe(tmp_path, select):
    path = tmp_path / 'extension.toml'
    document = {'devices': {'new': {'interfaces': ['newradio'], 'mount_height_m': 9}},
                'interfaces': {'newradio': {'tech': 'wisun', 'freq_mhz': 915, 'tx_power_dbm': 23, 'antenna_id': 'omni'}},
                'sets': {'selected': {'select': select}},
                'replacement': [{'from_set': 'selected', 'replace_with': 'new'}]}
    path.write_text(tomlkit.dumps(document))
    return path


def test_reader_keeps_canonical_entities_and_optional_evidence_without_csv():
    original = network(); before = deepcopy(original)
    snapshot = read_existing_network(original)
    assert snapshot.scenario == original['scenario'] and snapshot.result == original['result']
    tables = snapshot.tables()
    assert [d['device_id'] for d in tables['devices']] == ['rack-root', 'rack-leaf']
    assert [i['interface_id'] for i in tables['interfaces']] == ['radio-north', 'radio-south']
    tables['devices'][0]['rank'] = 999
    snapshot.scenario['sites'][0]['devices'].clear()
    original['scenario']['sites'].clear()
    assert len(snapshot.tables()['devices']) == 2
    assert snapshot.scenario == before['scenario']


def test_no_topology_or_profile_metadata_is_required_to_read_resolved_equipment():
    scenario = network()['scenario']; scenario.pop('devices')
    for device in scenario['sites'][0]['devices']:
        device.pop('device_profile')
    snapshot = read_existing_network(scenario)
    assert snapshot.result is None
    assert snapshot.tables()['planned_nodes'] == []
    assert snapshot.tables()['candidate_edges'] == scenario['net']['candidate_edges']


def test_standalone_snapshot_file_can_create_a_sibling_derived_project(tmp_path):
    original = network()
    path = tmp_path / 'network.json'; path.write_text(json.dumps(original))
    snapshot = read_existing_network(path)
    report = prepare_derived_project(snapshot, tmp_path / 'derived', recipe=recipe(tmp_path, "SELECT device_id FROM devices WHERE device_id = 'rack-leaf'"))
    assert report['changed_count'] == 1
    assert json.loads(path.read_text()) == original


def test_reader_prefers_saved_compilation_and_never_expands_csv(tmp_path):
    original = network()
    (tmp_path / 'compiled_scenario.json').write_text(json.dumps(original['scenario']))
    (tmp_path / 'scenario.toml').write_text('[broken')
    (tmp_path / 'result.json').write_text(json.dumps(original['result']))
    assert read_existing_network(tmp_path).scenario == original['scenario']
    (tmp_path / 'compiled_scenario.json').unlink()
    (tmp_path / 'scenario.toml').write_text('[files]\nnodes="missing.csv"')
    with pytest.raises(ReplacementSetError, match='resolved scenario'):
        read_existing_network(tmp_path)


def test_id_replacement_works_on_imported_network_with_unknown_rank_and_metric(tmp_path):
    original = network(); before = deepcopy(original)
    path = recipe(tmp_path, "SELECT device_id FROM devices WHERE device_id = 'rack-leaf'")
    destination = tmp_path / 'derived'
    report = prepare_derived_project(original, destination, recipe=path)
    assert report['changed_count'] == 1
    assert report['assignments'][0]['id'] == 'rack-leaf'
    derived = tomlkit.parse((destination / 'scenario.toml').read_text()).unwrap()
    site = derived['sites'][0]
    assert len(site['devices']) == 2
    assert site['devices'][0] == original['scenario']['sites'][0]['devices'][0]
    assert site['devices'][1]['device_id'] == 'rack-leaf'
    assert site['devices'][1]['mount_height_m'] == 9
    assert site['devices'][1]['asset_tag'] == 'original-asset'
    assert site['description'] == 'original location' and site['lat'] == -25.4
    assert report['affected_links'] == [{'src': 'radio-north', 'dst': 'radio-south', 'reason': 'interface_replaced'}]
    assert json.loads((destination / 'source_network.json').read_text()) == before
    assert original == before
    assert prepare_derived_project(original, destination, recipe=path) == report
    from cisei_lib.project_io import build_scenario
    assert build_scenario(destination).is_file()


@pytest.mark.parametrize('attribute', ['rank', 'preferred_link_metric'])
def test_missing_evidence_excludes_only_the_condition_requiring_it(tmp_path, attribute):
    original = network()
    sql = ("SELECT i.device_id FROM interfaces i JOIN planned_nodes n ON n.node_id=i.interface_id WHERE n.rank > 0" if attribute == 'rank' else
           "SELECT i.device_id FROM interfaces i JOIN planned_nodes n ON n.node_id=i.interface_id JOIN planned_edges e ON (e.src=n.node_id AND e.dst=n.parent) OR (e.dst=n.node_id AND e.src=n.parent) WHERE e.metric > 0")
    path = recipe(tmp_path, sql)
    report = prepare_derived_project(original, tmp_path / 'ranked', recipe=path)
    assert report['changed_count'] == 0
    assert json.loads((tmp_path / 'ranked/source_network.json').read_text())['result']['planned_nodes'][1]['rank'] is None
    # The same instances remain selectable without that evidence.
    path = recipe(tmp_path, "SELECT device_id FROM devices WHERE device_id = 'rack-leaf'")
    assert prepare_derived_project(original, tmp_path / 'by-id', recipe=path)['changed_count'] == 1


def test_preferred_relationship_does_not_require_a_calculated_metric(tmp_path):
    path = recipe(tmp_path, "SELECT p.device_id FROM planned_nodes n JOIN interfaces c ON c.interface_id=n.node_id JOIN interfaces p ON p.interface_id=n.parent WHERE c.device_id='rack-leaf'")
    report = prepare_derived_project(network(), tmp_path / 'parent', recipe=path)
    assert [a['id'] for a in report['assignments']] == ['rack-root']


@pytest.mark.parametrize('problem', ['unknown_link', 'duplicate_device', 'wrong_owner', 'foreign_result'])
def test_reader_rejects_inconsistent_networks(problem):
    original = network()
    if problem == 'unknown_link':
        original['result']['planned_edges'][0]['dst'] = 'missing'
    elif problem == 'duplicate_device':
        original['scenario']['sites'][0]['devices'][1]['device_id'] = 'rack-root'
    elif problem == 'wrong_owner':
        original['scenario']['sites'][0]['interfaces'][1]['device_id'] = 'missing'
    else:
        original['scenario']['build_report'] = {'inputs': {'input_hash': 'a'}}
        original['result']['project_run'] = {'inputs': {'input_hash': 'b'}}
    with pytest.raises(ReplacementSetError):
        read_existing_network(original)
