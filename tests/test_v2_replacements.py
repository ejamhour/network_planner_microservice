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
    assert prepare_derived_project(source,folder,recipe=recipe) == report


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


def test_separate_gateway_and_leaf_thresholds_keep_acceptable_lte(study,tmp_path):
    source,recipe,result,clients=study
    config=tomlkit.parse(recipe.read_text()).unwrap()
    config['replacement']['rules']=[
        dict(profile='lte_leaf',rank_lt=1.5,replace_with='lte_wisun_gateway'),
        dict(profile='lte_leaf',rank_gt=3.5,replace_with='wisun_router'),
        dict(profile='lte_leaf',rank_unreachable=True,replace_with='wisun_router')]
    recipe.write_text(tomlkit.dumps(config))
    values=dict(zip(clients[:5],[1.499,1.5,3.5,3.501,None]))
    for node in result['planned_nodes']:
        if node['site_id'] in values:node['rank']=values[node['site_id']]
    report=prepare_derived_project(source,tmp_path/'derived',recipe=recipe,result=result)
    assignments={row['site_id']:row for row in report['replacements']}
    assert [assignments[c]['new_profile'] for c in clients[:5]]==[
        'lte_wisun_gateway','lte_leaf','lte_leaf','wisun_router','wisun_router']
    assert assignments[clients[1]]['rule_index'] is None
    assert assignments[clients[2]]['rule_index'] is None
    assert assignments[clients[4]]['rule_index']==2
    # An absent planned-node rank is also explicitly unreachable.
    result['planned_nodes']=[n for n in result['planned_nodes'] if n['site_id']!=clients[4]]
    report=prepare_derived_project(source,tmp_path/'missing_rank',recipe=recipe,result=result)
    assert next(r for r in report['replacements'] if r['site_id']==clients[4])['rule_index']==2


@pytest.mark.parametrize('count,selected,shared',[(1,{0,2},False),(2,{0,1,2},False),(1,{0},True)])
def test_nearest_gateways_are_selected_per_deficient_leaf(study,tmp_path,count,selected,shared):
    source,recipe,result,clients=study
    config=tomlkit.parse(recipe.read_text()).unwrap()
    config['replacement']['rules']=[
        dict(profile='lte_leaf',rank_lt=1.5,replace_with='lte_wisun_gateway',
             nearest=dict(target_profile='wisun_router',count=count,limit_m=3000.0)),
        dict(profile='lte_leaf',rank_gt=3.5,replace_with='wisun_router')]
    recipe.write_text(tomlkit.dumps(config))
    for node in result['planned_nodes']:
        if node['site_id'] in clients:node['rank']=1.0 if node['site_id'] in clients[:4] else 4.0 if node['site_id'] in clients[4:7] else 3.0
    rows=list(csv.DictReader((source/'nodes.csv').open()))
    positions=[(0,0),(0,.005),(0,.01),(1,1),(0,.001),(0,.009),(5,5)]
    if shared:positions[5]=positions[4]
    for row in rows:
        if row['site_id'] in clients[:7]:
            row['lat'],row['lon']=positions[clients.index(row['site_id'])]
    with (source/'nodes.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    report=prepare_derived_project(source,tmp_path/'derived',recipe=recipe,result=result)
    converted={r['site_id'] for r in report['replacements'] if r['new_profile']=='lte_wisun_gateway'}
    assert converted=={clients[i] for i in selected}
    selection=report['gateway_selection'][0]
    assert selection['eligible_gateways']==4 and selection['selected_gateways']==len(selected)
    assert selection['target_count']==3
    assert len(selection['shortages'])==1
    assert selection['shortages'][0]['site_id']==clients[6]
    assert selection['shortages'][0]['available']==0
    assert selection['shortages'][0]['requested']==count
    assert selection['shortages'][0]['nearest_eligible_distance_m']>3000
    assert len(selection['links'])==2*count
    assignments={r['site_id']:r for r in report['replacements']}
    assert assignments[clients[3]]['new_profile']=='lte_leaf'
    assert all(assignments[c]['new_profile']=='wisun_router' for c in clients[4:7])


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
    (folder/'scenario.toml').write_bytes((folder/'scenario.toml').read_bytes()+b'\n# edited study\n')
    existing=(folder/'scenario.toml').read_bytes()
    with pytest.raises(FileExistsError):prepare_derived_project(source,folder,recipe=recipe,result=result)
    assert (folder/'scenario.toml').read_bytes()==existing


def test_preparation_rerun_regenerates_missing_report_and_preserves_study(study,tmp_path):
    source,recipe,result,_=study
    folder=tmp_path/'derived'
    report=prepare_derived_project(source,folder,recipe=recipe)
    (folder/'replacement_report.json').unlink()
    (folder/'result.json').write_text('saved planning output')
    (folder/'.session.json').write_text('existing session')
    before={p.name:p.read_bytes() for p in folder.iterdir()}
    assert prepare_derived_project(source,folder,recipe=recipe)==report
    assert json.loads((folder/'replacement_report.json').read_text())==report
    assert all((folder/name).read_bytes()==data for name,data in before.items())


def test_explicit_reapply_backs_up_old_study_and_removes_stale_outputs(study,tmp_path):
    source,recipe,result,_=study
    folder=tmp_path/'derived'
    prepare_derived_project(source,folder,recipe=recipe)
    (folder/'outputs').mkdir();(folder/'outputs/old.json').write_text('old output')
    for name in ('compiled_scenario.json','result.json','.session.json','notes.txt'):
        (folder/name).write_text('preserve '+name)
    before={p.relative_to(folder):p.read_bytes() for p in folder.rglob('*') if p.is_file()}
    config=tomlkit.parse(recipe.read_text());config['replacement']['rules'][0]['rank_lte']=4.0
    recipe.write_text(tomlkit.dumps(config))
    with pytest.raises(FileExistsError):prepare_derived_project(source,folder,recipe=recipe)
    report=prepare_derived_project(source,folder,recipe=recipe,reapply=True)
    assert all(r['new_profile']=='lte_wisun_gateway' for r in report['replacements'] if r['old_profile']=='lte_leaf')
    backup=folder/report['previous_project_backup']
    assert (backup/'inputs/nodes.csv').read_bytes()==before[Path('nodes.csv')]
    assert (backup/'generated/outputs/old.json').read_text()=='old output'
    assert not (folder/'outputs').exists() and not (folder/'result.json').exists()
    assert not (folder/'compiled_scenario.json').exists()
    assert (folder/'.session.json').read_bytes()==before[Path('.session.json')]
    assert (folder/'notes.txt').read_bytes()==before[Path('notes.txt')]


def test_reapply_publication_failure_restores_previous_study(study,tmp_path,monkeypatch):
    from cisei_planning_sdk_v2.authoring import replacements
    source,recipe,result,_=study
    folder=tmp_path/'derived';prepare_derived_project(source,folder,recipe=recipe)
    (folder/'outputs').mkdir();(folder/'outputs/old.json').write_text('old output')
    before={p.relative_to(folder):p.read_bytes() for p in folder.rglob('*') if p.is_file()}
    original=replacements.os.replace
    calls=[]
    def fail_once(src,dst):
        calls.append(dst)
        if len(calls)==2:raise OSError('publication failure')
        return original(src,dst)
    monkeypatch.setattr(replacements.os,'replace',fail_once)
    with pytest.raises(OSError,match='publication failure'):
        prepare_derived_project(source,folder,recipe=recipe,reapply=True)
    assert all((folder/name).read_bytes()==data for name,data in before.items())


def test_companion_escape_is_rejected_without_publishing(study,tmp_path):
    source,recipe,result,_=study
    config=tomlkit.parse((source/'scenario.toml').read_text())
    config['files']['secret']='../private.txt'
    (source/'scenario.toml').write_text(tomlkit.dumps(config))
    (tmp_path/'private.txt').write_text('not a project input')
    with pytest.raises(ValueError,match='inside the source project'):
        prepare_derived_project(source,tmp_path/'derived',recipe=recipe,result=result)
    assert not (tmp_path/'derived').exists()
