"""Replacement preparation is offline input authoring, with no fixed-topology modes."""
import csv
from copy import deepcopy
from pathlib import Path
import json
import shutil

import pytest
import tomlkit

from cisei_planning_sdk_v2.authoring import prepare_derived_project
from test_project_storage import storage, sdk_for


@pytest.fixture
def study(tmp_path):
    source=tmp_path/'source';source.mkdir()
    example=Path(__file__).resolve().parents[1]/'examples_v2/projects/v2_example_2_lte_simulation'
    for name in ('scenario.toml','nodes.csv'):shutil.copyfile(example/name,source/name)
    config=tomlkit.parse((source/'scenario.toml').read_text()).unwrap()
    rows=list(csv.DictReader((source/'nodes.csv').open()))
    clients=[r['site_id'] for r in rows if r['device_profile']=='lte_leaf']
    nodes=[dict(node_id=f"{row['site_id']}:d0:i{i}",site_id=row['site_id'],rank=(1.5 if row['site_id']==clients[0] else 3.0) if row['device_profile']=='lte_leaf' else 0)
           for row in rows for i,_ in enumerate(config['devices'][row['device_profile']]['interfaces'])]
    result={'rpl_nodes':deepcopy(nodes),'planned_nodes':nodes}
    (source/'result.json').write_text(json.dumps(result))
    legacy=Path(__file__).resolve().parents[1]/'examples/projects/example_3_LTE_hybrid/extension.toml'
    recipe=tomlkit.parse(legacy.read_text()).unwrap()
    for rule in recipe['replacement']['rules']:
        rule.pop('connected',None);rule.pop('rank',None)
    path=tmp_path/'extension.toml';path.write_text(tomlkit.dumps(recipe))
    return source,path,result,clients


def test_first_match_changes_equipment_not_roots_ranks_or_topology(study,tmp_path):
    source,recipe,result,clients=study
    before={p.name:p.read_bytes() for p in source.iterdir()}
    report=prepare_derived_project(source,tmp_path/'derived',recipe=recipe)
    folder=tmp_path/'derived'
    rows={r['site_id']:r for r in csv.DictReader((folder/'nodes.csv').open())}
    assert rows[clients[0]]['device_profile']=='lte_wisun_gateway'
    assert all(rows[name]['device_profile']=='wisun_router' for name in clients[1:])
    assert all(rows[name]['connected']=='False' and rows[name]['can_route']=='True' and rows[name]['rank']=='' for name in clients)
    assert sum(r['connected'].casefold()=='true' for r in rows.values())==5
    assert report['changed_count']==86
    assert report['replacements'][0]['rule_index'] in (0,1,None)
    config=tomlkit.parse((folder/'scenario.toml').read_text()).unwrap()
    assert 'candidate_edges' not in config['net'] and len(config['net']['connectivity'])==3
    assert 'replacement' not in config and 'topology' not in config
    assert (folder/'replacement_report.json').is_file()
    assert not (folder/'result.json').exists() and not (folder/'outputs').exists()
    assert not (folder/'.session.json').exists()
    assert {p.name:p.read_bytes() for p in source.iterdir()}==before
    with pytest.raises(FileExistsError):prepare_derived_project(source,folder,recipe=recipe)


def test_tags_first_match_and_new_columns_preserve_unmatched_profile_defaults(study,tmp_path):
    source,recipe,result,clients=study
    config=tomlkit.parse(recipe.read_text()).unwrap()
    config['replacement']['rules'][0].pop('rank_lte')
    config['replacement']['rules'][0]['tags']={'site_id':clients[0].upper()}
    recipe.write_text(tomlkit.dumps(config))
    rows=list(csv.DictReader((source/'nodes.csv').open()))
    fields=[name for name in rows[0] if name not in {'connected','can_route','kind','rank'}]
    with (source/'nodes.csv').open('w') as f:
        writer=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    # No rank rules means there is no need to read a solved result.
    (source/'result.json').unlink()
    report=prepare_derived_project(source,tmp_path/'derived',recipe=recipe)
    rows=list(csv.DictReader((tmp_path/'derived/nodes.csv').open()))
    assert sum(r['connected'].casefold()=='true' for r in rows)==5
    assert report['source_result_sha256'] is None
    assert next(r for r in rows if r['site_id']==clients[0])['device_profile']=='lte_wisun_gateway'


@pytest.mark.parametrize('change',['topology','rank','connected','unknown_profile','unknown_tag','ambiguous_rank','wrong_result'])
def test_invalid_inputs_do_not_publish_partial_projects(study,tmp_path,change):
    source,recipe,result,clients=study
    config=tomlkit.parse(recipe.read_text()).unwrap()
    if change=='topology':config['topology']={'mode':'installed'}
    elif change in {'rank','connected'}:config['replacement']['rules'][0][change]='copy' if change=='rank' else True
    elif change=='unknown_profile':config['replacement']['rules'][0]['replace_with']='absent'
    elif change=='unknown_tag':config['replacement']['rules'][0]['tags']={'absent':'x'}
    elif change=='ambiguous_rank':
        result['planned_nodes'].append(next(dict(n) for n in result['planned_nodes'] if n['site_id']==clients[0]))
    else:result['rpl_nodes'][0]['node_id']='different-project'
    recipe.write_text(tomlkit.dumps(config))
    with pytest.raises(ValueError):prepare_derived_project(source,tmp_path/'derived',recipe=recipe,result=result)
    assert not (tmp_path/'derived').exists()


def test_recipe_only_destination_and_input_companions(study,tmp_path):
    source,recipe,result,_=study
    folder=tmp_path/'derived';folder.mkdir();local=folder/'extension.toml';shutil.copyfile(recipe,local)
    config=tomlkit.parse((source/'scenario.toml').read_text())
    config['files']['extra']='data/input.txt'
    (source/'data').mkdir();(source/'data/input.txt').write_text('declared input only')
    (source/'scenario.toml').write_text(tomlkit.dumps(config))
    prepare_derived_project(source,folder,recipe=local,result=result)
    assert (folder/'data/input.txt').read_text()=='declared input only'
    assert local.read_bytes()==recipe.read_bytes()
    with pytest.raises(ValueError):prepare_derived_project(source,source,recipe=recipe)


def test_derived_inputs_validate_and_compile_on_server(study,storage,tmp_path):
    source,recipe,result,_=study
    _,api=storage;sdk=sdk_for(tmp_path/'workspace',api)
    folder=sdk.workspace/'projects/hybrid'
    prepare_derived_project(source,folder,recipe=recipe)
    project=sdk.open_project(folder);project.sync()
    assert project.validate()['valid']
    report=project.build()
    assert report['valid'],report
    assert (folder/'compiled_scenario.json').is_file()


def test_unreachable_rank_matches_fallback_and_conflicts_preserve_existing_data(study,tmp_path):
    source,recipe,result,clients=study
    for node in result['planned_nodes']:
        if node['site_id']==clients[0]:node['rank']=None
    folder=tmp_path/'derived'
    report=prepare_derived_project(source,folder,recipe=recipe,result=result)
    assigned=next(row for row in report['replacements'] if row['site_id']==clients[0])
    assert assigned['new_profile']=='wisun_router' and assigned['rule_index']==1
    existing=(folder/'scenario.toml').read_bytes()
    with pytest.raises(FileExistsError):prepare_derived_project(source,folder,recipe=recipe,result=result)
    assert (folder/'scenario.toml').read_bytes()==existing


def test_companion_escape_is_rejected_without_publishing(study,tmp_path):
    source,recipe,result,_=study
    config=tomlkit.parse((source/'scenario.toml').read_text())
    config['files']['secret']='../private.txt'
    (source/'scenario.toml').write_text(tomlkit.dumps(config))
    (tmp_path/'private.txt').write_text('not a project input')
    with pytest.raises(ValueError,match='inside the source project'):
        prepare_derived_project(source,tmp_path/'derived',recipe=recipe,result=result)
    assert not (tmp_path/'derived').exists()
