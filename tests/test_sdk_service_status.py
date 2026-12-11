from types import SimpleNamespace
import requests
from cisei_planning_sdk_v2 import SDKContext, service_status


def test_both_hub_formats_context_urls_and_no_registration(monkeypatch):
    calls = []
    def get(url, **kwargs):
        calls.append((url, kwargs))
        payload = {'hub': {'running': True}} if 'features' in url else {'status':'running'}
        return SimpleNamespace(status_code=200, json=lambda: payload)
    monkeypatch.setattr(requests, 'get', get)
    report = service_status(context=SDKContext(network_url='http://network.test', features_url='http://features.test'))
    assert report['valid']
    assert {url for url,_ in calls} == {'http://network.test/status','http://features.test/status'}
    assert all(kw == {'timeout':5.0,'allow_redirects':False} for _,kw in calls)


def test_failures_are_independent_and_explicit_overrides_work(monkeypatch):
    def get(url, **kwargs):
        if 'override' in url: raise requests.Timeout()
        return SimpleNamespace(status_code=503)
    monkeypatch.setattr(requests, 'get', get)
    report = service_status(network_url='http://override.test', features_url='http://features.test', timeout=2)
    assert not report['valid']
    assert 'timed out' in report['services'][0]['message']
    assert report['services'][1]['http_status'] == 503


def test_network_status_does_not_register_workers():
    from fastapi.testclient import TestClient
    from app.main_hub import hub_app, user_registry
    before = dict(user_registry)
    response = TestClient(hub_app).get('/status')
    assert response.status_code == 200 and response.json()['service'] == 'networking'
    assert user_registry == before
