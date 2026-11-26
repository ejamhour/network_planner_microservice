"""Explicit UI imports, portable rendering and modern local Mesh artifacts."""
from copy import deepcopy
from html.parser import HTMLParser
import json
from pathlib import Path
import subprocess
import sys

import pytest

from cisei_planning_sdk_v2.ui import NetworkView, ProposalView
from test_project_storage import storage
from test_project_runtime import runtime_session
from test_project_mesh import mesh_project


class Payload(HTMLParser):
    def __init__(self, document):
        super().__init__();self.active=False;self.value=None;self.feed(document)
    def handle_starttag(self, tag, attrs):
        if tag=='script' and dict(attrs).get('id')=='viewer-data':self.active=True
    def handle_endtag(self, tag):
        if tag=='script':self.active=False
    def handle_data(self, value):
        if self.active:self.value=json.loads(value)


@pytest.fixture
def network():
    rows=[dict(node_id='root:d0:i0',site_id='root',device_id='root:d0',x=0,y=0,connected=True),
          dict(node_id='a:d0:i0',site_id='a',device_id='a:d0',x=100,y=80),
          dict(node_id='a:d1:i0',site_id='a',device_id='a:d1',x=100,y=80),
          dict(node_id='b:d0:i0',site_id='b',device_id='b:d0',x=180,y=40)]
    return dict(working_crs='EPSG:31982',rpl_nodes=rows,
        planned_nodes=[dict(node_id='root:d0:i0',parent=None),dict(node_id='a:d0:i0',parent='root:d0:i0')],
        planned_edges=[dict(src='a:d0:i0',dst='root:d0:i0',metric=1)],candidate_edges=[])


def test_network_snapshot_has_no_history_or_service_calls(network,tmp_path):
    accepted=deepcopy(network)
    report={**network,'planned_nodes':[],'planned_edges':[],
        'mesh_network':{'phase':'expanding','latest_network':accepted,'iterations':[{'secret':'historical-secret'}]},
        'edge_features':{'secret':'raw-feature-secret'}}
    original=deepcopy(report)
    view=NetworkView(report)
    html=view.to_html();payload=Payload(html).value
    assert payload['network']['edges']==accepted['planned_edges']
    assert len(payload['network']['nodes'])==4
    assert 'historical-secret' not in html and 'raw-feature-secret' not in html
    assert 'connect-src \'none\'' in html
    assert 'fetch(' not in html and '<script src=' not in html
    assert report==original
    assert view.save_html(tmp_path/'network.html').read_text()==html
    with pytest.raises(ValueError):view.save_html(tmp_path/'scenario.toml')
    assert 'sandbox="allow-scripts"' in view._repr_html_()


def test_untrusted_artifact_strings_are_encoded(network):
    attack='</script><img src=x onerror=alert(1)>'
    network['rpl_nodes'][0]['site_id']=attack
    html=NetworkView(network,title=attack).to_html()
    assert attack not in html and Payload(html).value['title']==attack
    assert html.count('<script')==2


def test_graph_or_cell_results_and_missing_coordinates_remain_inspectable(network):
    network['rpl_nodes'][1].pop('x')
    view=NetworkView(network)
    assert len(Payload(view.to_html()).value['network']['nodes'])==4
    assert 'No projected coordinates available' in view.to_html()
    with pytest.raises(ValueError,match='accepted network'):NetworkView({'sites':[]})


def test_proposal_input_and_unavailable_search(network):
    proposal={'format':'mesh-link-proposal','version':1,'proposal_id':'abc','node_id':'a:d0:i0',
        'parent_id':'root:d0:i0','candidate':None,'step':{'attempts':[]}}
    view=ProposalView(proposal,network=network,decision={'proposal_id':'abc','state':'unavailable'})
    payload=Payload(view.to_html()).value
    assert payload['proposal']['network'] is None
    assert payload['proposal']['state']=='unavailable'
    with pytest.raises(ValueError,match='disagree'):
        ProposalView(proposal,network=network,decision={'proposal_id':'wrong','state':'applied'})


def test_modern_mesh_artifacts_can_be_viewed_offline(mesh_project,monkeypatch):
    _,_,_,project,_=mesh_project
    first=project.mesh.add_repeaters(max_rounds=1,geo_base_url='http://features.test',poll_interval=.01)
    assert first['valid']
    view=NetworkView.from_project(project.path)
    assert Payload(view.to_html()).value['network']['phase']=='expanding'
    project.mesh.add_repeaters(geo_base_url='http://features.test',poll_interval=.01)
    proposal=project.mesh.propose_link('a:d0:i0','p:d0:i0',geo_base_url='http://features.test',poll_interval=.01)
    assert proposal['can_apply']
    def offline(*a,**kw):pytest.fail('Viewers must never call a service')
    monkeypatch.setattr(project._client,'_request',offline)
    monkeypatch.setattr(project._client,'_worker_request',offline)
    document=ProposalView.from_project(project.path).to_html()
    payload=Payload(document).value
    assert payload['proposal']['state']=='awaiting_decision'
    assert payload['proposal']['network']['edges']
    assert 'graph' not in payload['proposal'] and 'iterations' not in payload['network']


def test_project_loader_refuses_external_proposal_path(tmp_path):
    folder=tmp_path/'project';(folder/'outputs/mesh').mkdir(parents=True)
    (folder/'outputs/mesh/proposal.json').write_text(json.dumps({'artifact':'../../../outside.json'}))
    with pytest.raises(ValueError,match='inside'):ProposalView.from_project(folder)


def test_core_ui_and_notebook_import_boundaries():
    code=r"""
import importlib.abc,sys
sys.path.insert(0,'client_sdk_v2/src')
class Block(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if fullname.startswith('cisei_planning_sdk_v2.ui') or fullname.split('.')[0] in {'IPython','ipywidgets','jupyter','app','cisei_lib','cisei_planning_sdk','pyvis','networkx'}:
   raise ImportError(fullname)
block=Block();sys.meta_path.insert(0,block)
from cisei_planning_sdk_v2 import PlanningClient
assert not any(n.startswith('cisei_planning_sdk_v2.ui') for n in sys.modules)
sys.meta_path.remove(block)
class NoNotebook(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if fullname.split('.')[0] in {'IPython','ipywidgets','jupyter','app','cisei_lib','cisei_planning_sdk','pyvis','networkx'}:raise ImportError(fullname)
sys.meta_path.insert(0,NoNotebook())
from cisei_planning_sdk_v2.ui import NetworkView,ProposalView,VisNetworkView
assert 'viewer-data' in VisNetworkView({'rpl_nodes':[],'planned_nodes':[],'planned_edges':[]}).to_html()
assert not any(n.startswith('IPython') or n.startswith('ipywidgets') for n in sys.modules)
"""
    subprocess.run([sys.executable,'-c',code],check=True,capture_output=True,text=True)
