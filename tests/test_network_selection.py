from copy import deepcopy
import json

import pytest

from cisei_planning_sdk_v2.authoring import select_network_groups, preview_replacements, ReplacementSetError
from test_existing_network import network, recipe


def test_groups_are_original_device_relations_and_actions_are_ordered():
    original = network(); before = deepcopy(original)
    preview = select_network_groups(original, {
        'leaf': {'select': "SELECT device_id FROM devices WHERE device_id='rack-leaf'"},
        'neighbors': {'select': 'SELECT d.device_id FROM devices d JOIN leaf t ON t.site_id=d.site_id'},
    }, replacements=[{'from_set': 'leaf', 'replace_with': 'new'}, {'from_set': 'neighbors', 'replace_with': 'second'}],
        profiles={'new': {}, 'second': {}})
    assert preview['sets'] == {'leaf': ['rack-leaf'], 'neighbors': ['rack-root', 'rack-leaf']}
    assert [(a['id'], a['replace_with']) for a in preview['assignments']] == [('rack-leaf', 'new'), ('rack-root', 'second')]
    assert preview['diagnostics'][-1]['excluded'] == [{'device_id': 'rack-leaf', 'reason': 'already_assigned'}]
    assert original == before
    preview['groups']['leaf']['devices'][0]['rank'] = 999
    assert original == before


def test_preferred_parent_join_ignores_secondary_edges_and_optional_metric():
    original = network()
    original['result']['planned_nodes'][1]['alternate_parents'] = ['radio-south']
    original['result']['planned_edges'][0]['metric'] = 4
    original['result']['metric_edges'] = [{'src': 'radio-north', 'dst': 'radio-south', 'metric': 100}]
    sql = '''SELECT p.device_id FROM planned_nodes n
             JOIN interfaces p ON p.interface_id=n.parent
             JOIN planned_edges e ON (e.src=n.node_id AND e.dst=n.parent) OR (e.dst=n.node_id AND e.src=n.parent)
             WHERE e.metric > 3'''
    preview = select_network_groups(original, {'parents': {'select': sql}})
    assert preview['sets']['parents'] == ['rack-root']
    original['result']['planned_edges'][0].pop('metric')
    assert select_network_groups(original, {'parents': {'select': sql}})['sets']['parents'] == []


def test_distance_uses_site_coordinates_and_group_device_membership():
    original = network()
    site = deepcopy(original['scenario']['sites'][0])
    site['site_id'] = 'far'; site['lon'] = -48
    site['devices'] = [{'device_id': 'far-device', 'device_profile': 'field'}]
    site['interfaces'] = []
    original['scenario']['sites'].append(site)
    groups = {'target': {'select': "SELECT device_id FROM devices WHERE device_id='rack-leaf'"},
              'nearby': {'select': '''SELECT d.device_id FROM devices d JOIN sites s ON s.site_id=d.site_id
                  WHERE EXISTS (SELECT 1 FROM target t JOIN sites ts ON ts.site_id=t.site_id
                   WHERE t.device_id <> d.device_id AND distance_m(s.lat,s.lon,ts.lat,ts.lon)<=3000)'''}}
    assert select_network_groups(original, groups)['sets']['nearby'] == ['rack-root']


def test_nullable_evidence_is_not_global_exclusion_or_unreachable():
    original = network()
    groups = {'ids': {'select': 'SELECT device_id FROM devices'},
              'ranked': {'select': 'SELECT i.device_id FROM interfaces i JOIN planned_nodes n ON n.node_id=i.interface_id WHERE n.rank > 1'},
              'unreachable': {'select': 'SELECT device_id FROM devices WHERE :has_calculated_solution'}}
    result = select_network_groups(original, groups)
    assert result['sets']['ids'] == ['rack-root', 'rack-leaf']
    assert result['sets']['ranked'] == result['sets']['unreachable'] == []


def test_union_cte_and_duplicate_device_ids_form_a_set():
    sql = '''WITH selected AS (SELECT device_id FROM devices)
             SELECT device_id FROM selected UNION ALL SELECT device_id FROM selected'''
    assert select_network_groups(network(), {'selected_devices': {'select': sql}})['sets']['selected_devices'] == ['rack-root', 'rack-leaf']


@pytest.mark.parametrize('sql', [
    'DELETE FROM devices', 'DROP TABLE devices', 'PRAGMA table_info(devices)',
    "ATTACH DATABASE '/tmp/not-created-cisei.sqlite' AS external",
    "SELECT load_extension('not-a-library') AS device_id", 'SELECT name AS device_id FROM sqlite_master',
    'SELECT device_id FROM devices; DELETE FROM devices',
    'WITH chosen AS (SELECT device_id FROM devices) DELETE FROM devices',
])
def test_sql_cannot_write_or_access_external_resources(sql):
    source = network(); before = deepcopy(source)
    with pytest.raises(ReplacementSetError):
        select_network_groups(source, {'rejected': {'select': sql}})
    assert source == before


@pytest.mark.parametrize('sql', ['SELECT node_id FROM planned_nodes', "SELECT 'unknown' AS device_id",
                                 'SELECT device_id, site_id FROM devices', 'SELECT device_id FROM later'])
def test_queries_must_return_existing_device_ids_from_available_relations(sql):
    with pytest.raises(ReplacementSetError):
        select_network_groups(network(), {'invalid': {'select': sql}})


def test_case_insensitive_names_cannot_shadow_source_tables():
    with pytest.raises(ReplacementSetError):
        select_network_groups(network(), {'Devices': {'select': 'SELECT device_id FROM devices'}})


def test_query_budget_stops_excessive_work():
    sql = 'SELECT a.device_id FROM devices a, devices b, devices c, devices d, devices e, devices f, devices g, devices h, devices i, devices j, devices k'
    with pytest.raises(ReplacementSetError, match='interrupted'):
        select_network_groups(network(), {'expensive': {'select': sql}}, max_query_steps=1000)


def test_preview_is_read_only_and_exposes_actual_fields(tmp_path):
    path = recipe(tmp_path, "SELECT device_id FROM devices WHERE device_id='rack-leaf'")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    result = preview_replacements(network(), recipe=path)
    assert result['groups']['selected']['device_ids'] == ['rack-leaf']
    assert result['assignments'][0]['replace_with'] == 'new'
    assert 'device_id' in result['schema']['devices'] and 'rank' in result['schema']['planned_nodes']
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


def test_noop_first_assignment_still_prevents_a_later_fallback():
    preview = select_network_groups(network(), {'all_devices': {'select': 'SELECT device_id FROM devices'}},
        replacements=[{'from_set': 'all_devices', 'replace_with': 'field'},
                      {'from_set': 'all_devices', 'replace_with': 'other'}], profiles={'field': {}, 'other': {}})
    assert preview['assignments'] == []
    assert all(r['reason'] == 'already_assigned' for r in preview['diagnostics'][-1]['excluded'])


def test_preview_can_select_equipment_without_original_profile_provenance():
    original = network()
    for device in original['scenario']['sites'][0]['devices']:
        device.pop('device_profile')
    preview = select_network_groups(original, {'leaf': {'select': "SELECT device_id FROM devices WHERE device_id='rack-leaf'"}},
        replacements=[{'from_set': 'leaf', 'replace_with': 'new'}], profiles={'new': {}})
    assert preview['assignments'][0]['original'] is None


def test_resolved_python_infinite_initial_rank_does_not_block_id_queries():
    original = network()
    original['scenario']['sites'][0]['devices'][1]['rank'] = float('inf')
    preview = select_network_groups(original, {'initial_infinity': {
        'select': 'SELECT device_id FROM devices WHERE rank = :infinity'}})
    assert preview['sets']['initial_infinity'] == ['rack-leaf']
    assert original['scenario']['sites'][0]['devices'][1]['rank'] == float('inf')


def test_notebook_preview_displays_equipment_and_escapes_query_text(tmp_path):
    from cisei_planning_sdk_v2.jupyter import show_replacement_preview
    path = recipe(tmp_path, "SELECT device_id FROM devices WHERE '<script>'='<script>'")
    preview = preview_replacements(network(), recipe=path)
    html = show_replacement_preview(preview).data
    assert 'rack-leaf' in html and 'rack-root' in html
    assert '<details>' in html and 'Devices to change' in html
    assert '&lt;script&gt;' in html and '<script>' not in html


def test_standard_views_keep_equipment_and_preferred_interface_identity():
    original = network()
    original['result']['planned_nodes'][1]['rank'] = 2
    original['result']['planned_edges'][0]['metric'] = 4
    preview = select_network_groups(original, {
        'located': {'select': 'SELECT device_id FROM equipment WHERE lat=-25.4'},
        'poor': {'select': 'SELECT device_id FROM preferred_links WHERE metric>3'},
        'parent': {'select': 'SELECT parent_device_id AS device_id FROM preferred_links WHERE metric>3'},
        'ranked': {'select': 'SELECT device_id FROM equipment_rank WHERE rank=2'},
    })
    assert preview['sets'] == {'located': ['rack-root', 'rack-leaf'], 'poor': ['rack-leaf'],
                               'parent': ['rack-root'], 'ranked': ['rack-leaf']}
    assert 'parent_interface_id' in preview['schema']['preferred_links']
    original['result']['planned_edges'][0].pop('metric')
    assert select_network_groups(original, {'poor': {'select':
        'SELECT device_id FROM preferred_links WHERE metric>3'}})['sets']['poor'] == []


def test_views_without_topology_do_not_invent_rank_or_links():
    original = network()['scenario']
    preview = select_network_groups(original, {
        'equipment_all': {'select': 'SELECT device_id FROM equipment'},
        'ranked': {'select': 'SELECT device_id FROM equipment_rank'},
        'links': {'select': 'SELECT device_id FROM preferred_links'},
    })
    assert len(preview['sets']['equipment_all']) == 2
    assert preview['sets']['ranked'] == preview['sets']['links'] == []


@pytest.mark.parametrize('name', ['equipment', 'Equipment_Rank', 'preferred_links'])
def test_named_groups_cannot_shadow_standard_views(name):
    with pytest.raises(ReplacementSetError):
        select_network_groups(network(), {name: {'select': 'SELECT device_id FROM devices'}})


def test_recipe_views_reuse_prior_sets_and_expose_columns():
    original = network(); before = deepcopy(original)
    p = select_network_groups(original, {
        'targets': {'select': "SELECT device_id FROM devices WHERE device_id='rack-leaf'"},
        'near': {'select': '''SELECT DISTINCT s.device_id FROM equipment s
            JOIN target_locations t ON t.device_id<>s.device_id
            WHERE distance_m(s.lat,s.lon,t.lat,t.lon)<=3000'''}},
        views={'target_locations': {'select': 'SELECT e.* FROM equipment e JOIN targets t ON t.device_id=e.device_id'}})
    assert p['sets']['near'] == ['rack-root']
    assert 'lat' in p['schema']['target_locations']
    assert original == before


@pytest.mark.parametrize('sql', [
    'SELECT * FROM absent', 'SELECT * FROM bad_view',
    'SELECT * FROM sqlite_master', "SELECT load_extension('x') AS x",
    'SELECT :threshold AS x', 'SELECT * FROM devices; DELETE FROM devices',
    'DELETE FROM devices',
])
def test_invalid_or_unsafe_views_are_rejected_even_if_unused(sql):
    with pytest.raises(ReplacementSetError):
        select_network_groups(network(), {'all_devices': {'select': 'SELECT device_id FROM devices'}},
                              views={'bad_view': {'select': sql}})


def test_view_cannot_hide_a_forward_set_reference():
    with pytest.raises(ReplacementSetError):
        select_network_groups(network(), {
            'first': {'select': 'SELECT device_id FROM deferred'},
            'later': {'select': 'SELECT device_id FROM devices'}},
            views={'deferred': {'select': 'SELECT * FROM later'}})


def test_views_and_sets_share_reserved_namespace():
    with pytest.raises(ReplacementSetError):
        select_network_groups(network(), {'same': {'select': 'SELECT device_id FROM devices'}},
                              views={'Same': {'select': 'SELECT * FROM equipment'}})
