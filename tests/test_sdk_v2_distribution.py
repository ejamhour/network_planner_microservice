import json
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app import routes_examples,routes_sdk
from cisei_planning_sdk_v2 import workspace


def test_v2_download_relocates_notebook_and_preserves_saved_projects(tmp_path,monkeypatch):
    source=tmp_path/'source'
    (source/'notebooks').mkdir(parents=True)
    (source/'projects/demo').mkdir(parents=True)
    (source/'projects/demo/result.json').write_text('{"saved":true}')
    (source/'.session.json').write_text('secret')
    notebook={'nbformat':4,'nbformat_minor':5,'metadata':{},'cells':[
        {'cell_type':'markdown','metadata':{},'source':['# Demo']},
        {'cell_type':'code','metadata':{},'execution_count':2,'outputs':[{'old':'output'}],
         'source':['project = open_source_example("demo", workspace="/workspaces/network_service/examples_v2")']} ]}
    (source/'notebooks/demo.ipynb').write_text(json.dumps(notebook))
    monkeypatch.setattr(routes_examples,'V2_EXAMPLES_DIR',source)
    app=FastAPI();app.include_router(routes_examples.router)
    with TestClient(app) as api:
        def get(url, **kwargs):
            response=api.get(url.replace('http://network',''))
            response.iter_content=response.iter_bytes
            return response
        monkeypatch.setattr(workspace.requests,'get',get)
        dest=workspace.init_workspace(tmp_path/'installed',base_url='http://network',features_url='http://features:8080')
        copied=json.loads((dest/'notebooks/demo.ipynb').read_text())
        assert str(dest) in ''.join(copied['cells'][2]['source'])
        assert 'http://features:8080' in ''.join(copied['cells'][1]['source'])
        assert copied['cells'][2]['outputs']==[]
        assert not (dest/'.session.json').exists()
        (dest/'projects/demo/result.json').write_text('user result')
        workspace.init_workspace(dest,base_url='http://network')
        assert (dest/'projects/demo/result.json').read_text()=='user result'


def test_v2_wheel_index_keeps_legacy_endpoint(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    dist=tmp_path/'dist';dist.mkdir()
    (dist/'cisei_planning_sdk-0.1.84-py3-none-any.whl').touch()
    (dist/'cisei_planning_sdk_v2-0.1.0-py3-none-any.whl').touch()
    app=FastAPI();app.include_router(routes_sdk.router)
    with TestClient(app) as api:
        response=api.get('/sdk/simple/cisei-planning-sdk-v2/')
        assert response.status_code==200 and 'cisei_planning_sdk_v2-' in response.text
        assert api.get('/sdk/simple/cisei-planning-sdk/').status_code==200
