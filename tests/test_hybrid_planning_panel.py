"""Verify workflow orchestration without network calls or modifying studies."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

from cisei_planning_sdk_v2.jupyter.panels import BasePlanningPanel, CellPlanningPanel, HybridPlanningPanel
from cisei_planning_sdk_v2.jupyter.panels import hybrid as ui


def panel(tmp_path):
    return HybridPlanningPanel(source=tmp_path/'phase1', destination=tmp_path/'phase2',
        recipe=tmp_path/'phase2/extension_sql.toml', technology_labels={'ge_orbit':'GE Orbit'})


def test_shared_base_and_constructing_panel_does_not_read_projects(tmp_path):
    p=panel(tmp_path)
    assert isinstance(p,BasePlanningPanel) and issubclass(CellPlanningPanel,BasePlanningPanel)
    assert p.project is None and not tmp_path.joinpath('phase2').exists()
    assert not p.buttons['preview'].disabled and p.buttons['solve'].disabled
    assert not p.reapply.value
    p.tabs.selected_index=4
    assert p.project is None


def test_preview_prepare_and_graph_actions_use_original_projects(tmp_path,monkeypatch):
    p=panel(tmp_path); calls=[]
    report={'format':'cisei-network-selection-preview','groups':{},'diagnostics':[]}
    monkeypatch.setattr(ui,'preview_replacements',lambda source,**kw:calls.append(('preview',source,kw)) or report)
    monkeypatch.setattr(ui,'prepare_derived_project',lambda source,dest,**kw:calls.append(('prepare',source,dest,kw)) or {'selection_preview':report})
    asyncio.run(p.run('preview')); assert p.last_error is None
    p.reapply.value=True
    asyncio.run(p.run('prepare')); assert p.last_error is None
    assert calls[0][1]==tmp_path/'phase1'
    assert calls[1][1:3]==(tmp_path/'phase1',tmp_path/'phase2')
    assert calls[1][3]['reapply'] is True
    data={'valid':True,'rpl_nodes':[],'candidate_edges':[]}
    graph=SimpleNamespace(build_candidate_edges=lambda **kw:calls.append(('candidates',kw)) or data,
        get_candidate_edges=lambda:data,solve=lambda **kw:calls.append(('solve',kw)) or {'valid':True})
    project=SimpleNamespace(graph=graph,close=lambda:calls.append(('close',)))
    p.project=project;p._buttons()
    monkeypatch.setattr(ui,'compute_graph_metrics',lambda proj,**kw:calls.append(('metrics',kw)) or {'valid':True,'complete':True,'metrics':[]})
    monkeypatch.setattr(p,'_render_solution',lambda:calls.append(('view_solution',)))
    for action in ('candidates','metrics','solve','close'):
        asyncio.run(p.run(action)); assert p.last_error is None
    assert p.project is None
    assert any(x[0]=='metrics' and x[1]['feature_group']=='terrain_propagation' for x in calls)
    assert p.views[2].children and p.views[3].children


def test_failed_action_reports_error_and_releases_controls(tmp_path,monkeypatch):
    p=panel(tmp_path)
    def fail(*a,**kw): raise ValueError('Saved source network is unavailable.')
    monkeypatch.setattr(ui,'preview_replacements',fail)
    asyncio.run(p.run('preview'))
    assert isinstance(p.last_error,ValueError) and not p.busy
    assert not p.buttons['preview'].disabled


def test_panel_notebook_shares_projects_and_has_no_callback_code():
    root=Path(__file__).resolve().parents[1]
    n=json.loads((root/'examples_v2/notebooks/v2_example_3_lte_hybrid_panel.ipynb').read_text())
    code=[''.join(c['source']) for c in n['cells'] if c['cell_type']=='code']
    for s in code:
        compile(s,'<notebook>','exec',flags=__import__('ast').PyCF_ALLOW_TOP_LEVEL_AWAIT)
        assert 'def ' not in s and 'on_click' not in s
    assert 'LTE_hybrid_phase1' in ''.join(code) and 'LTE_hybrid_phase2' in ''.join(code)
    assert not any('LTE_hybrid_phase2_panel' in s for s in code)


def test_saved_views_restore_without_replanning(tmp_path,monkeypatch):
    p=panel(tmp_path); calls=[]
    data={'valid':True,'rpl_nodes':[],'candidate_edges':[]}
    graph=SimpleNamespace(get_candidate_edges=lambda:calls.append('candidates') or data,
        get_metrics=lambda:calls.append('metrics') or {'valid':True,'complete':True,'metrics':[]},
        get_solution=lambda:calls.append('solution') or {'valid':True})
    p.project=SimpleNamespace(graph=graph,status=lambda:{'operations':{
        'graph.'+name:{'ready':True} for name in ('get_candidate_edges','get_metrics','get_solution')}})
    p._buttons()
    monkeypatch.setattr(p,'_render_solution',lambda:None)
    asyncio.run(p.run('saved'))
    assert p.last_error is None and calls==['candidates','metrics','solution']
    assert p.candidates is not None and p.solution is not None


def test_prepare_conflict_explains_keep_or_backed_up_reapply(tmp_path,monkeypatch):
    from cisei_planning_sdk_v2.authoring import ReplacementSetError
    p=panel(tmp_path)
    def conflict(*a,**kw):
        raise ReplacementSetError('Prepared inputs differ; phase 2 already contains a different study.')
    monkeypatch.setattr(ui,'prepare_derived_project',conflict)
    asyncio.run(p.run('prepare'))
    assert 'Open phase 2' in p.status.value
    assert 'Back up and replace existing phase 2 inputs' in p.status.value
    assert 'No files were replaced' in p.status.value
    assert not p.reapply.value and not p.busy


def test_invalid_recipe_is_not_reported_as_an_existing_project(tmp_path,monkeypatch):
    from cisei_planning_sdk_v2.authoring import ReplacementSetError
    p=panel(tmp_path)
    def invalid(*a,**kw): raise ReplacementSetError('Set gateway_candidates: unknown column.')
    monkeypatch.setattr(ui,'prepare_derived_project',invalid)
    asyncio.run(p.run('prepare'))
    assert 'unknown column' in p.status.value
    assert 'already contains' not in p.status.value
