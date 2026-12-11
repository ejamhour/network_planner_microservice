"""Distributed examples reopen solved without private journals or RF work."""
import json
from pathlib import Path
import shutil
import pytest
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session

NAMES=('v2_example_1_lte_planning','v2_example_2_lte_simulation',
       'LTE_hybrid_phase1','LTE_hybrid_phase2','v2_example_4_mesh_basic','v2_e06_agu_redesign')


@pytest.mark.parametrize('name',NAMES)
def test_public_snapshot_restores_solved_without_features(runtime_session,tmp_path,name):
    _,api,runtime=runtime_session
    source=Path(__file__).resolve().parents[1]/'examples_v2/projects'/name
    workspace=tmp_path/'workspace'
    folder=workspace/'projects'/name
    shutil.copytree(source,folder,ignore=lambda root,names:[n for n in names if n.startswith('.') or n in ('views','preparation_backups','migration.zip')])
    assert not (folder/'.session.json').exists()
    async def forbidden(**kwargs):
        pytest.fail('Reopening the solved distribution must not request Features')
    runtime.get_geo_pool=forbidden
    client=sdk_for(workspace,api)
    p=client.open_project(folder)
    assert p.sync()['input_hash']
    restored=p.restore()
    assert restored['valid'],restored
    assert restored['restored']['planning'] and restored['restored']['features']
    assert p.activate()['valid']
    status=p.status()
    assert status['saved_boundary'] in ('solution','mesh_pruned')
    kind=json.loads((folder/'outputs/planning/checkpoint.json').read_text())['planner']
    assert status['operations'][f'{kind}.evaluate_paths']['ready']
    assert getattr(p,kind).get_solution()['valid']
