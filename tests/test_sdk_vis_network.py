"""CDN-backed alternative keeps rendering separate from SDK and planning."""
from copy import deepcopy
from html.parser import HTMLParser
import json

import pytest

from cisei_planning_sdk_v2.ui import NetworkView, VisNetworkView
from test_sdk_viewers import network, Payload
from test_project_storage import storage
from test_project_runtime import runtime_session
from test_project_mesh import mesh_project


class Scripts(HTMLParser):
    def __init__(self, html):
        super().__init__();self.external=[];self.feed(html)
    def handle_starttag(self, tag, attrs):
        attrs=dict(attrs)
        if tag=='script' and 'src' in attrs:self.external.append(attrs)


def test_second_renderer_uses_pinned_cdn_and_keeps_saved_coordinates(network,tmp_path):
    original=deepcopy(network)
    view=VisNetworkView(network)
    html=view.to_html();payload=Payload(html).value
    assert payload['layout']=='topology'
    assert payload['network']['nodes']==network['rpl_nodes']
    assert payload['network']['edges']==network['planned_edges']
    assert network==original
    scripts=Scripts(html).external
    assert len(scripts)==1
    assert scripts[0]['src']=='https://cdnjs.cloudflare.com/ajax/libs/vis-network/9.1.2/dist/vis-network.min.js'
    assert scripts[0]['integrity']=='sha512-LnvoEWDFrqGHlHmDD2101OrLcbsfkrzoSpvtSQtxK3RMnRV0eOkhhBN2dXHKRrUU8p2DGRTk35n4O8nWSVe1mQ=='
    assert scripts[0]['crossorigin']=='anonymous'
    assert 'connect-src \'none\'' in html and 'fetch(' not in html
    assert 'No planning or feature API calls' in html
    assert view.save_html(tmp_path/'alternative.html').read_text()==html
    assert 'sandbox="allow-scripts"' in view._repr_html_()
    assert not Scripts(NetworkView(network).to_html()).external


def test_explicit_geographic_mode_and_invalid_layout(network):
    assert Payload(VisNetworkView(network,layout='geographic').to_html()).value['layout']=='geographic'
    with pytest.raises(ValueError,match='layout'):VisNetworkView(network,layout='historical')


def test_user_strings_cannot_terminate_embedded_script(network):
    attack='</script><img src=x onerror=alert(1)>'
    network['rpl_nodes'][0]['site_id']=attack
    html=VisNetworkView(network,title=attack).to_html()
    assert attack not in html and Payload(html).value['title']==attack
    assert len(Scripts(html).external)==1


def test_alternative_uses_modern_project_snapshot_offline(mesh_project,monkeypatch):
    _,_,_,project,_=mesh_project
    report=project.mesh.add_repeaters(max_rounds=1,geo_base_url='http://features.test',poll_interval=.01)
    assert report['valid']
    def no_request(*args,**kwargs):pytest.fail('Generating HTML must not contact services or CDN')
    monkeypatch.setattr(project._client,'_request',no_request)
    monkeypatch.setattr(project._client,'_worker_request',no_request)
    view=VisNetworkView.from_project(project.path)
    payload=Payload(view.to_html()).value
    assert payload['network']['phase']=='expanding'
    assert payload['network']['edges']


def test_solution_controls_have_explicit_threshold_and_keep_source_unchanged(network, tmp_path):
    from types import SimpleNamespace
    from cisei_planning_sdk_v2.jupyter.cell import show_cell_solution
    source = deepcopy(network)
    path = tmp_path / 'result.json'
    path.write_text(json.dumps(source))
    project = SimpleNamespace(path=tmp_path)
    view = show_cell_solution(project, {'valid': True})
    assert Payload(view.to_html()).value['solution_controls'] == {'enabled': True, 'edge_threshold': 2.0}
    assert 'Edge-metric threshold' in view.to_html()
    assert 'Evaluation of displayed links and parent choices' in view.to_html()
    assert json.loads(path.read_text()) == source
    assert Payload(VisNetworkView(network).to_html()).value['solution_controls']['enabled'] is False


@pytest.mark.parametrize('value', [-1, float('inf'), float('nan'), True, '2'])
def test_solution_threshold_rejects_invalid_values(network, value):
    with pytest.raises(ValueError, match='edge_threshold'):
        VisNetworkView(network, solution_controls=True, edge_threshold=value)


def test_graph_candidate_helper_forwards_technology_labels():
    from cisei_planning_sdk_v2.jupyter.graph import show_graph_candidates
    report = {'valid': True, 'rpl_nodes': [], 'candidate_edges': []}
    view = show_graph_candidates(report, technology_labels={'wisun': 'GE Orbit'})
    assert view._payload['technology_labels'] == {'wisun': 'GE Orbit'}
    assert '"technology_labels": {"wisun": "GE Orbit"}' in view.to_html()


def test_edge_hit_testing_uses_screen_pixels_at_geographic_scales(network):
    import re
    import shutil
    import subprocess
    node=shutil.which('node')
    if node is None: pytest.skip('Node.js needed for viewer interaction test')
    html=VisNetworkView(network).to_html()
    helper=re.search(r'function nearestScreenEdge\(.*?\n}\n',html,re.S).group(0)
    script=helper+'''
    const assert=require('assert');
    // The segment is already projected to CSS pixels: its source-coordinate
    // distance/zoom does not change the eight-pixel interaction tolerance.
    const edges=[{id:'radio',a:{x:10,y:30},b:{x:510,y:30}}];
    assert.equal(nearestScreenEdge({x:250,y:36},edges),'radio');
    assert.equal(nearestScreenEdge({x:250,y:40},edges),null);
    assert.equal(nearestScreenEdge({x:530,y:30},edges),null);
    assert.equal(nearestScreenEdge({x:250,y:30},[]),null);
    assert.equal(nearestScreenEdge({x:10,y:30},[{id:'internal',a:{x:10,y:30},b:{x:10,y:30}}]),null);
    assert.equal(nearestScreenEdge({x:250,y:31},[...edges,{id:'closer',a:{x:10,y:31},b:{x:510,y:31}}]),'closer');
    '''
    subprocess.run([node,'-e',script],check=True,capture_output=True,text=True)
    assert 'clickedEdge(event.pointer?.DOM)' in html
    assert 'source.hidden||target.hidden' in html
    assert 'canvasToDOM(a)' in html


def test_rank_layout_is_generic_and_only_available_with_saved_solution(network):
    data=deepcopy(network)
    data['planned_nodes']=[{'node_id':data['rpl_nodes'][0]['node_id'],'rank':0}]
    payload=Payload(VisNetworkView(data,layout='rank').to_html()).value
    assert payload['rank_layout_available'] and payload['layout']=='rank'
    report={'rpl_nodes':data['rpl_nodes'],'candidate_edges':[]}
    assert not Payload(VisNetworkView.from_candidates(report).to_html()).value['rank_layout_available']
    with pytest.raises(ValueError,match='requires'):
        VisNetworkView.from_candidates(report,layout='rank')


def test_rank_layout_preserves_numeric_rank_and_separates_nearby_nodes():
    import shutil,subprocess
    from pathlib import Path
    node=shutil.which('node')
    if node is None:pytest.skip('Node.js needed for layout algorithm test')
    helper=(Path(__file__).resolve().parents[1]/'client_sdk_v2/src/cisei_planning_sdk_v2/ui/_rank_layout.js').read_text()
    script='''
    const assert=require('assert');
    const data={nodes:['root1','root2','a','b','close','unknown'].map(node_id=>({node_id,rank:0})),
      planned:[{node_id:'root1',rank:0},{node_id:'root2',rank:0},
       {node_id:'a',rank:1,parent:'root1'},{node_id:'b',rank:1,parent:'root1'},
       {node_id:'close',rank:1.01,parent:'a'}]};
    const before=JSON.stringify(data),p=rankPositions(data),byId=new Map(p.map(n=>[n.id,n]));
    assert.equal(byId.get('root1').y,0);assert.equal(byId.get('root2').y,0);
    assert.equal(byId.get('a').y,180);assert.equal(byId.get('close').y,1.01*180);
    assert(byId.get('unknown').y>byId.get('close').y);
    for(const a of p)for(const b of p)if(a.id!==b.id&&Math.abs(a.y-b.y)<100)assert(Math.abs(a.x-b.x)>=200);
    assert.deepEqual(rankPositions(data),p);assert.equal(JSON.stringify(data),before);
    assert.deepEqual(rankPositions({nodes:[],planned:[]}),[]);
    '''
    subprocess.run([node,'-e',helper+script],check=True,capture_output=True,text=True)


def test_mesh_candidate_view_uses_explicit_saved_geometry_and_not_solved_rank(network):
    report={'candidate_edges':[{'src':network['rpl_nodes'][0]['node_id'],
                               'dst':network['rpl_nodes'][1]['node_id']}], 'counts':{'candidate_edges':1}}
    view=VisNetworkView.from_candidates(report,network=network)
    payload=Payload(view.to_html()).value
    assert payload['network']['nodes']==network['rpl_nodes']
    assert payload['network']['edges']==report['candidate_edges']
    assert payload['network']['planned']==[]
    assert not payload['rank_layout_available']


def test_input_configuration_shows_only_original_roles_without_result_or_poles():
    from test_existing_network import network as configuration
    original=configuration()['scenario']
    payload=Payload(VisNetworkView.from_configuration(original).to_html()).value
    assert payload['network']['edges']==[] and payload['network']['planned']==[]
    assert not payload['rank_layout_available']
    rows=payload['network']['nodes']
    assert len(rows)==2 and rows[0]['role']=='Root / POP'
    assert rows[1]['role']=='Leaf'


def test_mesh_expansion_summary_is_read_only_and_escapes_names(network):
    from cisei_planning_sdk_v2.ui import MeshExpansionView
    source=deepcopy(network)
    source['mesh_network']={'latest_network':deepcopy(network),'expansion_status':'paused',
        'expansion_pending':['leaf<2>'],'selected_repeaters':['pole1'],
        'steps':[{'step':1,'source':'leaf<1>','selected_destination':'root',
                  'attempts':[{}], 'applied_iteration':1}]}
    view=MeshExpansionView(source);html=view.to_html()
    assert '1 construction steps' in html and '1 selected repeaters' in html
    assert 'leaf&lt;1&gt;' in html and 'leaf&lt;2&gt;' in html
    assert 'leaf<1>' not in html and 'Applied' in html
    assert source['mesh_network']['expansion_status']=='paused'


def test_project_defaults_and_explicit_sources(network, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from cisei_planning_sdk_v2 import context
    from cisei_planning_sdk_v2.ui import MeshExpansionView
    folder = tmp_path / 'first'
    (folder / 'outputs/planning').mkdir(parents=True)
    (folder / 'outputs/planning/checkpoint.json').write_text(json.dumps({'planner':'mesh'}))
    report = {**deepcopy(network), 'mesh_network': {
        'latest_network': deepcopy(network), 'expansion_status':'paused', 'steps':[],
        'expansion_pending':[], 'required_interfaces':[], 'selected_repeaters':[]}}
    (folder / 'outputs/mesh_preparation.json').write_text(json.dumps(report))
    project = SimpleNamespace(path=folder)
    monkeypatch.setattr(context, '_current_project', project)
    expected = VisNetworkView.from_project(project)._payload['network']
    assert VisNetworkView()._payload['network'] == expected
    assert VisNetworkView.from_project()._payload['network'] == expected
    assert MeshExpansionView()._mesh == report['mesh_network']
    assert MeshExpansionView.from_project(project)._mesh == report['mesh_network']
    candidates = {'candidate_edges': network['planned_edges']}
    assert VisNetworkView.from_candidates(candidates)._payload['network']['nodes'] == network['rpl_nodes']
    assert VisNetworkView(network)._payload['network']['edges'] == network['planned_edges']
    second = tmp_path / 'second'
    (second / 'outputs/planning').mkdir(parents=True)
    (second / 'outputs/planning/checkpoint.json').write_text(json.dumps({'planner':'graph'}))
    (second / 'result.json').write_text(json.dumps(network))
    assert VisNetworkView.from_project(SimpleNamespace(path=second))._payload['network']['edges'] == network['planned_edges']
    context._clear_current_project(SimpleNamespace(path=second))
    assert context.get_current_project() is project
    context._clear_current_project(project)
    with pytest.raises(ValueError, match='No default project'):
        VisNetworkView()
    # Explicit files work even after the default project is closed.
    assert VisNetworkView(second / 'result.json')._payload['network']['edges'] == network['planned_edges']


def test_configuration_and_evaluation_project_defaults(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from cisei_planning_sdk_v2 import context
    from cisei_planning_sdk_v2.ui import PathEvaluationView
    from test_existing_network import network as configuration
    (tmp_path / 'compiled_scenario.json').write_text(json.dumps(configuration()['scenario']))
    monkeypatch.setattr(context, '_current_project', SimpleNamespace(path=tmp_path))
    assert VisNetworkView.from_configuration()._payload['network']['phase'] == 'input configuration'
    assert VisNetworkView.from_configuration(context.get_current_project())._payload['network']['planned'] == []
    evaluation = {'network_evaluation': {'path_metric':'path', 'network_metric':'network',
        'network_score':1.0, 'path_scores':{'a':1.0}, 'summary':{'path_count':1,
        'worst_path':{'score':1.0}, 'quantiles':{'p50':1.0}}}}
    (tmp_path / 'result.json').write_text(json.dumps(evaluation))
    assert PathEvaluationView()._data == PathEvaluationView(context.get_current_project())._data


def test_focused_pair_highlights_saved_link_or_adds_only_local_preview(network):
    edge = network['planned_edges'][0]
    pair = [edge['src'], edge['dst']]
    original = deepcopy(network)
    view = VisNetworkView(network, focus_pair=pair)
    assert view._payload['focus_pair'] == pair
    assert view._payload['network']['edges'] == network['planned_edges']
    assert network == original
    preview_source = deepcopy(network)
    preview_source['planned_edges'] = []
    preview = VisNetworkView(preview_source, focus_pair=pair)
    assert preview._payload['network']['edges'][0]['selection_preview'] is True
    assert preview_source['planned_edges'] == []
    assert 'graph.setSelection({nodes:[src,dst]' in preview.to_html()
    assert 'graph.fit({nodes:[src,dst]' in preview.to_html()
    with pytest.raises(ValueError, match='two different saved interfaces'):
        VisNetworkView(network, focus_pair=(pair[0], 'missing'))


def test_selection_preview_style_is_dashed_and_explicit(network):
    import re, shutil, subprocess
    node = shutil.which('node')
    if node is None:
        pytest.skip('Node.js needed for preview style test')
    html = VisNetworkView(network).to_html()
    helper = re.search(r'function edgeOptions\(.*?\n}\n', html, re.S).group(0)
    script = '''const assert=require('assert');
    const isInternalLink=()=>false,edgeVisible=()=>true,solutionEnabled=false;
    ''' + helper + '''
    const edge=edgeOptions({id:'preview',src:'a',dst:'b',record:{selection_preview:true}},true);
    assert.deepEqual(edge.dashes,[6,4]);
    assert.equal(edge.label,'Selection preview');
    assert.equal(edge.width,4);
    '''
    subprocess.run([node, '-e', script], check=True, capture_output=True, text=True)
