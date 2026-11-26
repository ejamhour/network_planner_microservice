"""A converted legacy solution resumes through ordinary SDK/API restoration."""
import json
from pathlib import Path

import pytest

from app.project_runtime.legacy_mesh_migration import migrate_project
from cisei_lib.planners import GraphPlanner, MeshPlanner
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session, worker_disconnect
from test_project_mesh import mesh_project, prepare


def test_legacy_conversion_and_normal_restore_without_replanning(mesh_project, tmp_path, monkeypatch):
    _, api, runtime, old, _ = mesh_project
    costs = prepare(old)
    assert old.mesh.compute_metrics(edge_metrics=costs)['complete']
    assert old.mesh.solve()['valid']
    assert old.mesh.remove_unused_repeaters()['valid']
    original = json.loads((old.path / 'result.json').read_bytes())
    (old.path / 'features.json').write_text(json.dumps(runtime.feature_caches[old.project_id].export()))
    digest_before = (old.path / 'result.json').read_bytes()

    def forbidden(*args, **kwargs):
        pytest.fail('Migration/restore must not search, solve or compute RF metrics')

    monkeypatch.setattr(GraphPlanner, 'run_rpl', forbidden)
    monkeypatch.setattr(GraphPlanner, 'compute_edge_metrics', forbidden)
    monkeypatch.setattr(MeshPlanner, 'add_repeaters', forbidden)
    destination = old._client.workspace / 'projects/converted'
    audit = migrate_project(old.path, destination, target=2, hard_limit=5)
    assert audit['recomputed'] is False
    assert (old.path / 'result.json').read_bytes() == digest_before
    # A different user/project, as required by one-active-project-per-user.
    worker_disconnect(runtime)
    client = sdk_for(old._client.workspace, api)
    project = client.open_project(destination)
    project.sync()
    restored = project.restore(archive=destination / 'migration.zip')
    assert restored['valid'], restored
    assert all(restored['restored'][key] for key in ('compiled', 'features', 'planning')), restored
    activation = project.activate()
    assert activation['valid'] and activation['checkpoint_restored'], activation
    saved = project.mesh.get_solution()
    assert saved['planned_nodes'] == original['planned_nodes']
    assert saved['planned_edges'] == original['planned_edges']
    assert runtime.feature_caches[project.project_id].records


def test_failed_migration_leaves_source_and_destination_untouched(mesh_project, tmp_path):
    _, _, runtime, old, _ = mesh_project
    costs = prepare(old)
    assert old.mesh.compute_metrics(edge_metrics=costs)['complete']
    assert old.mesh.solve()['valid']
    (old.path / 'features.json').write_text(json.dumps(runtime.feature_caches[old.project_id].export()))
    before = (old.path / 'result.json').read_bytes()
    destination = tmp_path / 'bad-migration'
    # Change the saved installed radio position without changing the inputs.
    result = json.loads(before)
    result['mesh_network']['solution_scenario']['sites'][0]['x'] += 10
    (old.path / 'result.json').write_text(json.dumps(result))
    with pytest.raises(ValueError, match='configuration differs'):
        migrate_project(old.path, destination, target=2, hard_limit=20)
    assert not destination.exists()


def test_e06_archive_restores_exact_network_and_cache(runtime_session, tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[1] / 'examples_v2/projects/v2_e06_agu_redesign'
    if not (source / 'features.json').is_file():
        pytest.skip('Completed e06 demonstration data is not installed')
    _, api, runtime = runtime_session
    original = json.loads((source / 'result.json').read_bytes())
    def forbidden(*args, **kwargs):
        pytest.fail('e06 migration must reuse saved data without replanning')
    monkeypatch.setattr(GraphPlanner, 'run_rpl', forbidden)
    monkeypatch.setattr(GraphPlanner, 'compute_edge_metrics', forbidden)
    monkeypatch.setattr(MeshPlanner, 'add_repeaters', forbidden)
    monkeypatch.setattr(runtime, 'get_geo_pool', forbidden)
    workspace = tmp_path / 'client'
    destination = workspace / 'projects/e06'
    audit = migrate_project(source, destination, target=3.25, hard_limit=6.54)
    assert audit['feature_entries'] == 8426
    client = sdk_for(workspace, api)
    project = client.open_project(destination)
    project.sync()
    restored = project.restore(archive=destination / 'migration.zip')
    assert restored['valid'], restored
    assert all(restored['restored'][key] for key in ('compiled', 'features', 'planning'))
    assert project.activate()['checkpoint_restored']
    saved = project.mesh.get_solution()
    assert saved['planned_nodes'] == original['planned_nodes']
    assert saved['planned_edges'] == original['planned_edges']
    assert len(runtime.feature_caches[project.project_id].records) == 8426
    assert runtime.feature_caches[project.project_id].export()['entries'] == json.loads((source / 'features.json').read_bytes())['entries']
    assert len(saved['mesh_network']['quality']['segments_above_target']) == 5
    assert len(saved['attached_equipment']) == 39
    assert project.mesh.path_options()
    worker_disconnect(runtime)
    assert project.activate()['checkpoint_restored']
    assert project.mesh.get_solution()['planned_edges'] == original['planned_edges']
