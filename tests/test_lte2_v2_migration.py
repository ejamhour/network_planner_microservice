"""Preserve the LTE 450 study while exercising v2 compilation and batching."""
import csv
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest
import tomlkit

from cisei_planning_sdk_v2.jupyter import compute_cell_metrics
from cisei_planning_sdk_v2.jupyter.replanning import _example_client
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / 'examples/projects/example_2_LTE_simulation'
MIGRATED = ROOT / 'examples_v2/projects/v2_example_2_lte_simulation'


def test_inputs_preserve_domain_assumptions_and_custom_metric():
    assert (MIGRATED / 'nodes.csv').read_bytes() == (LEGACY / 'nodes.csv').read_bytes()
    old = tomlkit.parse((LEGACY / 'scenario.toml').read_text()).unwrap()
    new = tomlkit.parse((MIGRATED / 'scenario.toml').read_text()).unwrap()
    old['files'] = {'nodes': old['instances'].pop('source')}
    assert new == old
    assert (ROOT / 'examples_v2/metrics/lte450_link_margin.toml').read_bytes() == (
        ROOT / 'examples/metrics/lte450_link_margin.toml').read_bytes()
    rows = list(csv.DictReader((MIGRATED / 'nodes.csv').open()))
    assert len(rows) == 91
    assert sum(row['device_profile'] == 'lte_leaf' for row in rows) == 86
    assert sum(row['device_profile'] == 'cell_sector_3x120' for row in rows) == 5


def test_lte2_compiles_generates_scores_and_solves_with_stub_features(runtime_session, tmp_path):
    _, api, runtime = runtime_session
    sdk = sdk_for(tmp_path / 'client', api)
    folder = sdk.workspace / 'projects/v2_example_2_lte_simulation'
    folder.mkdir(parents=True)
    for name in ("scenario.toml", "nodes.csv"):
        shutil.copyfile(MIGRATED / name, folder / name)
    project = sdk.open_project(folder)
    project.sync()
    assert project.validate()['valid']
    report = project.build()
    assert report['valid'], report
    assert project.activate()['valid']
    candidates = project.cell.build_candidate_edges(sector_aware=True, limit_m=None, degree=None)
    assert candidates['valid'] and candidates['candidate_edges']
    assert len(candidates['rpl_nodes']) == 101  # 15 sectors + 86 clients.
    from collections import Counter
    limited = project.cell.build_candidate_edges(degree=3)
    counts = Counter(edge['dst'] for edge in limited['candidate_edges'])
    assert len(counts) == 86 and set(counts.values()) == {3}
    assert len(limited['candidate_edges']) == 258
    candidates = project.cell.build_candidate_edges()
    assert len(candidates['candidate_edges']) == 430

    class Geo:
        async def get_features(self, *args, **kwargs):
            return {'fspl': 120.0, 'delta_diffra': 0.0, 'dist_m': 1000.0}
    async def pool(**kwargs): return Geo()
    runtime.get_geo_pool = pool
    metrics = compute_cell_metrics(project, geo_base_url='http://features.test',
                                   batch_size=200, geo_timeout=300.0)
    assert metrics['valid'] and metrics['complete'], metrics
    assert metrics['metrics']
    # These stub losses give limiting margin 7 dB -> cost 1.3.
    radio_costs = [row['metric'] for row in metrics['metrics'] if row['metric'] != 0]
    assert radio_costs and all(cost == pytest.approx(1.3) for cost in radio_costs), sorted(set(radio_costs))
    assert (folder / 'outputs/features/index.json').is_file()
    assert (folder / 'outputs/planning/checkpoint.json').is_file()
    solution = project.cell.solve(max_edge_metric=None, parent_set_size=1)
    assert solution['valid'], solution
    assert (folder / 'result.json').is_file()
    assert project.cell.get_solution()['valid']
    assert project.cell.get_metrics()['complete']
    project.close()


def test_batch_helper_advances_and_stops_on_invalid_report(capsys):
    reports = [dict(valid=True, complete=False, batch={'next_offset':20,'total_links':43}),
               dict(valid=True, complete=False, batch={'next_offset':40,'total_links':43}),
               dict(valid=True, complete=True, batch={'next_offset':43,'total_links':43})]
    calls = []
    def compute(**kw): calls.append(kw); return reports[len(calls)-1]
    project = SimpleNamespace(cell=SimpleNamespace(compute_metrics=compute))
    assert compute_cell_metrics(project, geo_base_url='http://features',geo_timeout=300) is reports[-1]
    assert [c['batch_offset'] for c in calls] == [0,20,40]
    assert all(c['geo_timeout']==300 and c['batch_size']==20 for c in calls)
    assert '43/43' in capsys.readouterr().out
    calls.clear(); reports[0]={'valid':False, 'issues':[{'message':'Unavailable'}]}
    assert not compute_cell_metrics(project)['valid'] and len(calls)==1


def test_batch_helper_rejects_stalled_progress_and_does_not_retry_delivery():
    from cisei_planning_sdk_v2 import OutputDeliveryError
    calls=[]
    def stalled(**kw): calls.append(kw); return {'valid':True, 'complete':False,'batch':{'next_offset':20}}
    project=SimpleNamespace(cell=SimpleNamespace(compute_metrics=stalled))
    with pytest.raises(ValueError,match='did not advance'):
        compute_cell_metrics(project,batch_offset=20)
    assert len(calls)==1
    def fail(**kw): calls.append(kw); raise OutputDeliveryError('op',None,'disk')
    project.cell.compute_metrics=fail
    with pytest.raises(OutputDeliveryError): compute_cell_metrics(project)
    assert len(calls)==2
    for size in (0,-1,True,1.5):
        with pytest.raises(ValueError):compute_cell_metrics(project,batch_size=size)
    sdk, folder=_example_client('v2_example_2_lte_simulation',ROOT/'examples_v2',None,timeout=1900)
    assert sdk.timeout==1900 and folder==MIGRATED
