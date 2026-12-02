"""Named cache versions coexist without discarding existing features."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.feature_cache import CachedGeo, FeatureCache
from app.project_runtime.execution_routes import MetricBody
from cisei_lib.io.async_geo_service_pool import AsyncGeoServicePool, FeatureRequest
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session
from test_placement_output import make_project


def test_names_are_persistent_independent_and_default_is_compatible():
    async def exercise():
        calls=[]
        class Pool:
            async def get_features(self,*a,**kw):
                calls.append(kw)
                return {'dist_m':len(calls)}
        class Runtime:
            async def get_geo_pool(self,**kw):return Pool()
        runtime=Runtime();cache=FeatureCache()
        args=dict(tx=(1,2),rx=(3,4),tx_ha=7,rx_ha=7,freq_mhz=450)
        def named(name): return CachedGeo(runtime,cache,cache_name=name,base_url='http://geo')
        assert (await named(None).get_features(**args))['dist_m']==1
        assert (await named('default').get_features(**args))['dist_m']==1
        assert (await named('terrain-v1').get_features(**args))['dist_m']==2
        assert (await named('full-v2').get_features(**args))['dist_m']==3
        assert (await named('terrain-v1').get_features(**args))['dist_m']==2
        cache=FeatureCache.from_document(json.loads(json.dumps(cache.export())))
        assert (await named('full-v2').get_features(**args))['dist_m']==3
        assert (await named(None).get_features(**args))['dist_m']==1
        assert len(calls)==3 and len(cache.records)==3
    asyncio.run(exercise())


def test_pool_separates_names_without_sending_them_to_features():
    pool=AsyncGeoServicePool.__new__(AsyncGeoServicePool)
    result=SimpleNamespace(response=None,kind='json',data={'status':'OK','data':{'fspl':100}})
    client=Mock();client.link.return_value=client.request.return_value=client.link_features.return_value=result
    one=FeatureRequest((1,2),(3,4),7,7,450,{'_cache_name':'one'})
    two=FeatureRequest((1,2),(3,4),7,7,450,{'_cache_name':'two'})
    assert pool._make_key(one)!=pool._make_key(two)
    assert pool._extract_blocking(client,one)=={'fspl':100}
    assert '_cache_name' not in client.link.call_args.kwargs


def test_named_cache_survives_close_restore_and_preserves_old_values(runtime_session,tmp_path):
    _,api,runtime=runtime_session
    project,_=make_project(sdk_for(tmp_path/'client',api), metric_spec='version=1\nresult="metric"\n[expressions]\nmetric="features.dist_m / 100.0"')
    assert project.cell.apply_sector_orientations()['valid']
    calls=[]
    class Pool:
        async def get_features(self,*a,**kw):
            calls.append(kw)
            return {'dist_m':100.0}
    async def get_pool(**kw):return Pool()
    runtime.get_geo_pool=get_pool
    assert project.cell.compute_metrics(geo_base_url='http://geo')['complete']
    initial=len(calls);assert initial>0
    assert project.cell.compute_metrics(geo_base_url='http://geo',feature_cache_name='terrain-v1')['complete']
    assert len(calls)==2*initial
    assert project.cell.compute_metrics(geo_base_url='http://geo')['complete']
    assert len(calls)==2*initial
    # Start a named sequence, then refuse a switch before restarting at offset zero.
    project.cell.compute_metrics(geo_base_url='http://geo',feature_cache_name='terrain-v1',batch_size=1)
    failure=project.cell.compute_metrics(geo_base_url='http://geo',feature_cache_name='new-v2',batch_size=1,batch_offset=1)
    assert not failure['valid']
    assert len(calls)==2*initial
    assert project.cell.compute_metrics(geo_base_url='http://geo', feature_group='terrain_propagation')['complete']
    assert len(calls)==3*initial
    assert any(call.get('_feature_group')=='terrain_propagation' for call in calls)
    failed=project.cell.compute_metrics(geo_base_url='http://geo',feature_group='full',batch_offset=1,batch_size=1)
    assert not failed['valid']
    project.close()
    project=project._client.open_project(project.path,mode='new')
    project.sync();assert project.restore()['valid'];assert project.activate()['valid']
    async def no_geo(**kw):pytest.fail('Restored named/default cache should not call Features')
    runtime.get_geo_pool=no_geo
    for name in ('terrain-v1','default'):
        assert project.cell.compute_metrics(geo_base_url='http://geo',feature_cache_name=name)['complete']
    assert project.cell.compute_metrics(geo_base_url='http://geo',feature_group='terrain_propagation')['complete']
    project.close()


@pytest.mark.parametrize('name',['','../bad','white space','a'*65])
def test_reject_invalid_cache_names(name):
    with pytest.raises(ValueError):MetricBody(feature_cache_name=name)


def test_group_selects_terrain_endpoint_and_isolates_cache_even_with_same_name():
    async def exercise():
        cache=FeatureCache();calls=[]
        result=SimpleNamespace(response=None,kind='json',data={'status':'OK','data':{'fspl':100,'delta_diffra':2}})
        client=Mock();client.request.return_value=result
        pool=AsyncGeoServicePool.__new__(AsyncGeoServicePool)
        class Pool:
            async def get_features(self,tx,rx,**kw):
                calls.append(kw)
                return pool._extract_blocking(client,FeatureRequest(tx,rx,kw.pop('tx_ha'),kw.pop('rx_ha'),kw.pop('freq_mhz'),kw))
        class Runtime:
            async def get_geo_pool(self,**kw):return Pool()
        args=dict(tx=(1,2),rx=(3,4),tx_ha=7,rx_ha=7,freq_mhz=450)
        geo=CachedGeo(Runtime(),cache,feature_group='terrain_propagation',base_url='http://geo')
        await geo.get_features(**args)
        await geo.get_features(**args)
        assert len(calls)==1
        client.link.assert_not_called();client.link_features.assert_not_called()
        assert client.request.call_args.args==('terrain_propagation',)
        assert client.request.call_args.kwargs['body']['freq_mhz']==450
        entry=next(iter(cache.records.values()))
        assert entry['request']['options']=={'_cache_name':'terrain_propagation','_feature_group':'terrain_propagation'}
        restored=FeatureCache.from_document(cache.export())
        geo.cache=restored
        await geo.get_features(**args)
        assert len(calls)==1
        terrain=FeatureRequest((1,2),(3,4),7,7,450,{'_cache_name':'same','_feature_group':'terrain_propagation'})
        full=FeatureRequest((1,2),(3,4),7,7,450,{'_cache_name':'same'})
        assert pool._make_key(terrain)!=pool._make_key(full)
    asyncio.run(exercise())
    with pytest.raises(ValueError):MetricBody(feature_group='unknown')
