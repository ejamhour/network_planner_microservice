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
