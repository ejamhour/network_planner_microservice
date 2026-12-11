"""Connection defaults and explicit overrides are shared by planning and inspection."""
from types import SimpleNamespace
import pytest
from cisei_planning_sdk_v2 import SDKContext, PlanningClient, configure_context, get_context
from cisei_planning_sdk_v2.planners.mesh import MeshPlanning
from cisei_planning_sdk_v2.planners.cell import CellPlanning
import cisei_planning_sdk_v2.context as contexts


@pytest.fixture(autouse=True)
def isolated_context(monkeypatch):
    monkeypatch.setattr(contexts, '_context', SDKContext(network_url='http://network.test', features_url='http://features.test'))


def test_context_client_defaults_overrides_and_snapshot(tmp_path):
    configure_context(network_url='http://new-network.test/', features_url='http://remote.test:8080', network_timeout=900, features_timeout=300)
    client = PlanningClient(workspace=tmp_path)
    assert client.base_url == 'http://new-network.test' and client.timeout == 900
    override = PlanningClient('http://override.test', workspace=tmp_path, timeout=12)
    assert override.base_url == 'http://override.test' and override.timeout == 12
    configure_context(features_url='http://later.test')
    assert client.context.features_url == 'http://remote.test:8080'
    assert get_context().features_url == 'http://later.test'


def test_planning_defaults_and_overrides(tmp_path, monkeypatch):
    configure_context(features_url='http://remote.test', features_timeout=333)
    client = PlanningClient(workspace=tmp_path)
    project = SimpleNamespace(_client=client)
    mesh = MeshPlanning(project)
    calls = []
    monkeypatch.setattr(mesh, '_start', lambda kind, body, **kw: calls.append((kind, body)))
    mesh.add_repeaters(wait=False)
    mesh.propose_link('a', 'b', wait=False)
    assert all(body['geo_base_url'] == 'http://remote.test' and body['geo_timeout'] == 333 for _,body in calls)
    mesh.add_repeaters(geo_base_url='http://override.test', geo_timeout=17, wait=False)
    assert calls[-1][1]['geo_base_url'] == 'http://override.test' and calls[-1][1]['geo_timeout'] == 17
    for operations in (mesh, CellPlanning(project)):
        monkeypatch.setattr(operations, '_request', lambda *a, **kw: kw['json'])
        assert operations.compute_metrics()['geo_timeout'] == 333
        assert operations.compute_metrics()['geo_base_url'] == 'http://remote.test'
        assert operations.compute_metrics(geo_timeout=19, geo_base_url='http://one.test')['geo_timeout'] == 19


def test_features_inspector_uses_project_context_and_overrides(tmp_path):
    pytest.importorskip('ipywidgets')
    from cisei_planning_sdk_v2.jupyter.cell import CellLinkInspector
    configure_context(features_url='http://remote.test', features_timeout=300)
    project = SimpleNamespace(_client=PlanningClient(workspace=tmp_path))
    inspector = CellLinkInspector(project, {}, link_resolver=lambda *a: None)
    assert inspector.features_url == 'http://remote.test' and inspector.features_timeout == 300
    explicit = CellLinkInspector(project, {}, features_url='http://override.test', features_timeout=25, link_resolver=lambda *a: None)
    assert explicit.features_url == 'http://override.test' and explicit.features_timeout == 25


@pytest.mark.parametrize('settings', [{'network_timeout': 0}, {'features_timeout': float('inf')}, {'features_url': 'not-a-url'}, {'debug': 'yes'}])
def test_invalid_configuration_does_not_replace_context(settings):
    before = get_context()
    with pytest.raises(ValueError):
        configure_context(**settings)
    assert get_context() is before


def test_inspection_constructs_features_client_with_context_timeout(tmp_path, monkeypatch):
    pytest.importorskip('ipywidgets')
    import sys
    from types import ModuleType
    from cisei_planning_sdk_v2.jupyter.cell import CellLinkInspector
    calls = []
    class Features:
        def __init__(self, url, **kwargs):
            calls.append((url, kwargs))
            self.client = self
        def link(self, *args, **kwargs):
            calls.append((args, kwargs))
        def link_profile(self):
            return {'profile': []}
    module = ModuleType('cisei_features_sdk.notebook')
    module.FeaturesNotebook = Features
    monkeypatch.setitem(sys.modules, 'cisei_features_sdk.notebook', module)
    configure_context(features_url='http://remote.test', features_timeout=300)
    project = SimpleNamespace(_client=PlanningClient(workspace=tmp_path))
    inspector = CellLinkInspector(project, {'candidate_edges': [{'src': 'a', 'dst': 'b'}]},
        link_resolver=lambda *a: {'valid': True, 'link': {'tx': [1,2], 'rx': [3,4], 'tx_ha': 7, 'rx_ha': 8, 'freq_mhz': 900}})
    inspector.link.value = ('a','b')
    inspector._inspect(None)
    assert calls[0] == ('http://remote.test', {'timeout': 300})
    assert inspector.status.value == 'Showing the selected link.'


def test_mesh_server_passes_timeout_to_features_transport(monkeypatch):
    from app.project_runtime import mesh_operations as operations
    from app.project_runtime.mesh import MeshBatchBody
    captured = {}
    monkeypatch.setattr(operations, 'prepare_mesh_inputs', lambda *args: {})
    def geographic_client(*args, **kwargs):
        captured.update(kwargs)
        return object()
    monkeypatch.setattr(operations, 'CachedGeo', geographic_client)
    monkeypatch.setattr(operations, 'MeshPlanner', lambda *args, **kwargs: kwargs)
    runtime = SimpleNamespace(planning_scenarios={'project': {}}, active_project={}, feature_caches={})
    body = MeshBatchBody(geo_base_url='http://remote.test', geo_timeout=333)
    operations.new_engine(runtime, None, {'project_id':'project'}, {}, body.geo_base_url, geo_timeout=body.geo_timeout)
    assert captured['base_url'] == 'http://remote.test' and captured['timeout'] == 333
    assert MeshBatchBody().geo_timeout == 120
