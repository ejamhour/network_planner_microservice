"""Explicit offline conversion of saved Mesh results into normal restore archives.

Inputs: a project folder with declared inputs, result.json and features.json.
Output: a separate folder containing copied inputs, migration.zip and an audit.
No source result is overwritten. No search, RF request or solve is performed.
Run with python -m app.project_runtime.legacy_mesh_migration --help.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile, ZIP_STORED

import tomlkit

from app.feature_cache import FeatureCache
from app.session import UserRuntime
from app.planning_support import CandidateEdgeBuildBody
from cisei_lib.planners import GraphPlanner, PlanningScenario
from cisei_lib.project_io.project_store import ProjectStore
from cisei_lib.project_io.project_sync import sync_archive
from cisei_lib.project_io.project_operations import project_report, load_project_scenario
from cisei_lib.project_io.output_files import file_identity, write_json_output
from .planning_checkpoints import _restore_graph, restore_mesh_preparation, mesh_report
from .operation_delivery import publish_project_operation
from .execution import ExecutionState, _fingerprint, mesh_execution_parameters


def saved_mesh_graph(result, base_scenario, hard_limit):
    """Rehydrate saved parents and costs; reject incompatible or unsafe imports."""
    network = result['mesh_network']
    if network['phase'] not in {'solved', 'pruned'}:
        raise ValueError('Migration currently requires a saved solved/pruned Mesh result')
    scenario = PlanningScenario.from_config_dict(network['solution_scenario'])
    graph = GraphPlanner(scenario)
    base = GraphPlanner(base_scenario)
    known = {node.node_id: node for node in graph.rpl_nodes}
    from cisei_lib.project_io.placements import effective_placements
    saved_placements = effective_placements(scenario)['placements']
    for iid, placement in effective_placements(base_scenario)['placements'].items():
        if saved_placements.get(iid) != placement:
            raise ValueError(f'Saved antenna placement differs from current inputs: {iid}')
    for node in base.rpl_nodes:
        saved = known.get(node.node_id)
        if saved is None or node.connected != saved.connected or node.rpl_relay != saved.rpl_relay:
            raise ValueError(f'Saved scenario changes required interface {node.node_id}')
        if node.pos_utm != saved.pos_utm or node.extra != saved.extra:
            raise ValueError(f'Saved radio configuration differs from current inputs: {node.node_id}')
    parent_graph, _ = GraphPlanner._saved_parent_graph(result)
    metric_values = {frozenset((edge['src'], edge['dst'])): edge['metric'] for edge in result['metric_edges']}
    for edge in result['planned_edges']:
        if metric_values.get(frozenset((edge['src'], edge['dst']))) != edge['metric']:
            raise ValueError('Saved selected link cost disagrees with its metric inventory')
        if edge['metric'] > hard_limit:
            raise ValueError(f"Saved link {edge['src']} -> {edge['dst']} exceeds hard_limit: {edge['metric']}")
    metrics = result['metric_edges']
    candidates = result['candidate_edges']
    from cisei_lib.planners.graph.geo_rpl_agnostic import GeoRPL
    rpl = GeoRPL()
    rpl.set_nodes(graph.rpl_nodes)
    nodes = []
    for row in result['planned_nodes']:
        attrs = dict(rpl.G.nodes[row['node_id']])
        for key in ('node_index', 'connected', 'rpl_relay', 'rank', 'advertised_rank', 'parent', 'alternate_parents'):
            if key in row:
                attrs[key] = row[key]
        nodes.append({'id': row['node_id'], 'attrs': attrs})
    document = {'scenario': scenario.to_config_dict(include_sites=True),
        'candidates': [{'src': edge['src'], 'dst': edge['dst'],
                        'attrs': {key: value for key, value in edge.items() if key not in {'src', 'dst'}}}
                       for edge in candidates],
        'candidates_built': True, 'metrics': metrics,
        'solution': {'nodes': nodes, 'edges': [{'src': edge['src'], 'dst': edge['dst'],
                        'attrs': {key: value for key, value in edge.items() if key not in {'src', 'dst'}}}
                       for edge in result['planned_edges']],
                     'max_edge_metric': hard_limit,
                     'parent_set_size': max((len(row.get('alternate_parents', [])) + 1 for row in result['planned_nodes']), default=1)}}
    restored = _restore_graph(document)
    actual = restored.to_result_dict()
    for key in ('planned_nodes', 'planned_edges'):
        if actual[key] != result[key]:
            raise ValueError(f'Migration would change saved {key}')
    if set(parent_graph) != {row['node_id'] for row in actual['planned_nodes']}:
        raise ValueError('Invalid saved parent graph')
    return restored


def _input_names(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _input_names(child)
    elif isinstance(value, list):
        for child in value:
            yield from _input_names(child)
    else:
        raise ValueError('Invalid [files] declaration')


def migrate_project(source, destination, *, target, hard_limit, project_path=None):
    """Create a portable archive using existing sync/build/publish contracts."""
    from cisei_lib.planners.mesh.options import MeshNetworkOptions
    MeshNetworkOptions(segment_threshold=target, hard_limit=hard_limit)
    source, destination = Path(source).resolve(), Path(destination).absolute()
    if destination.exists() or destination.resolve().is_relative_to(source):
        raise ValueError('Migration destination must be new and outside the source project')
    original = json.loads((source / 'result.json').read_bytes())
    cache = FeatureCache.from_document(json.loads((source / 'features.json').read_bytes()))
    document = tomlkit.parse((source / 'scenario.toml').read_text(encoding='utf-8'))
    document.setdefault('mesh', {})['segment_threshold'] = target
    document['mesh']['hard_limit'] = hard_limit
    # Assemble everything privately; failed conversion leaves no destination.
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.mesh-migration-', dir=destination.parent) as temporary:
        staging = Path(temporary)
        package = staging / 'package'
        package.mkdir()
        names = sorted({'scenario.toml', *_input_names(document.get('files', {}).unwrap() if hasattr(document.get('files', {}), 'unwrap') else document.get('files', {}))})
        for name in names:
            path = (source / name).resolve()
            if not path.is_relative_to(source):
                raise ValueError('Migration currently requires project-local declared inputs')
            target_path = package / name
            if name == 'scenario.toml':
                target_path.write_text(tomlkit.dumps(document), encoding='utf-8')
            else:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target_path)
        store = ProjectStore(staging / 'server')
        relative = project_path or 'projects/' + destination.name
        identity = store.create(relative)
        with ZipFile(staging / 'inputs.zip', 'w', compression=ZIP_STORED) as archive:
            members = []
            for name in names:
                size, digest = file_identity(package / name)
                archive.write(package / name, relative + '/' + name)
                members.append({'path': relative + '/' + name, 'size': size, 'sha256': digest})
            archive.writestr('.sync-manifest.json', json.dumps({'version': 1, 'project_path': relative,
                'scenario_file': relative + '/scenario.toml', 'files': members}))
        sync_archive(store, identity['project_id'], identity['recovery_token'], staging / 'inputs.zip')
        built = project_report(store, identity, compile_scenario=True)
        if not built['valid']:
            raise ValueError(f'Inputs cannot be compiled: {built}')
        loaded, scenario = load_project_scenario(store, identity)
        graph = saved_mesh_graph(original, scenario, hard_limit)
        inputs = {key: loaded[key] for key in ('project_id', 'input_revision', 'input_hash')}
        controls = {'segment_threshold': target, 'hard_limit': hard_limit}
        mesh = restore_mesh_preparation(store, identity, inputs, scenario, controls, original)
        mesh.graph = graph
        mesh.candidates_built = True
        mesh.pruned = original['mesh_network']['phase'] == 'pruned'
        mesh.final_threshold = hard_limit
        # Legacy fingerprints used another input layout; record, do not reuse.
        mesh.expansion_fingerprint = _fingerprint([scenario.to_json_dict(), controls])
        mesh.expansion_scenario_fingerprint = _fingerprint(scenario.to_json_dict())
        runtime = UserRuntime()
        project_id = identity['project_id']
        runtime.active_project = inputs
        runtime.active_compiled_hash = loaded['compiled_sha256']
        runtime.planning_scenarios[project_id] = scenario
        runtime.planning_planners[project_id] = graph
        runtime.mesh_planners[project_id] = mesh
        runtime.candidate_options[project_id] = CandidateEdgeBuildBody(planner='mesh')
        runtime.feature_caches[project_id] = cache
        from cisei_lib.project_io.placements import effective_placements
        metric_requests = [{'supplied_metrics': True}]
        provenance = {'kind': 'legacy_mesh_migration', 'original_result_sha256': file_identity(source / 'result.json')[1],
            'original_features_sha256': file_identity(source / 'features.json')[1],
            'original_segment_threshold': original['mesh_network']['segment_threshold'],
            'compiled_sha256': runtime.active_compiled_hash,
            'quality_target': target, 'hard_limit': hard_limit,
            'mesh': mesh_execution_parameters(mesh),
            'planner': 'mesh',
            'candidates': runtime.candidate_options[project_id].model_dump(),
            'candidate_hash': _fingerprint(sorted([list(edge) for edge in graph.candidate_edges])),
            'metric_hash': _fingerprint(sorted([[a, b, value] for (a, b), value in graph.edge_metrics.items()])),
            'metric_requests': metric_requests,
            'effective_placements_hash': _fingerprint(effective_placements(graph.scenario)),
            'solve': {'max_edge_metric': hard_limit, 'parent_set_size': graph.last_parent_set_size},
            'recomputed': False}
        solution_hash = _fingerprint(provenance)
        runtime.planning_runs[project_id] = ExecutionState(metric_requests=metric_requests,
                                                         metrics_ready=True, solution_hash=solution_hash)
        modern = deepcopy(original)
        modern['mesh_network'] = mesh_report(mesh)['mesh_network']
        modern['project_run'] = {'planner': 'mesh', 'inputs': inputs, 'parameters': provenance, 'parameter_hash': solution_hash}
        from .planning_checkpoints import project_equipment
        from cisei_lib.project_io.operation_outputs import OperationOutputs
        outputs = OperationOutputs(store, identity)
        modern['attached_equipment'] = project_equipment(runtime, outputs)
        write_json_output(outputs.destination('result.json'), modern)
        envelope = publish_project_operation(runtime, store, identity, uuid4().hex,
            {'method': 'MIGRATE', 'source_sha256': provenance['original_result_sha256']},
            {'valid': True, 'stage': 'legacy_mesh_migration', **inputs})
        inventory = envelope['outputs']
        manifest = {'version': 1, 'source_project_id': project_id,
            'checkpoints': {key: inventory for key in ('compiled', 'features', 'planning')},
            'extras': [], 'objects': []}
        seen = set()
        with ZipFile(package / 'migration.zip', 'w', compression=ZIP_STORED, allowZip64=True) as archive:
            for item in inventory['files'] + inventory.get('requires', []):
                if item['sha256'] in seen:
                    continue
                seen.add(item['sha256'])
                path, _ = outputs.download(inventory['operation_id'], item['path'])
                archive.write(path, 'objects/' + item['sha256'])
                manifest['objects'].append({'sha256': item['sha256'], 'size': item['size']})
            archive.writestr('.restore-manifest.json', json.dumps(manifest, allow_nan=False))
        audit = {**provenance, 'quality': modern['mesh_network']['quality'],
            'planned_nodes': len(modern['planned_nodes']), 'planned_edges': len(modern['planned_edges']),
            'feature_entries': len(cache.records), 'attached_equipment': len(modern['attached_equipment'])}
        write_json_output(package / 'migration-report.json', audit)
        package.rename(destination)
    return audit


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--target', type=float, required=True)
    parser.add_argument('--hard-limit', type=float, required=True)
    parser.add_argument('--project-path', help='Workspace-relative path; defaults to projects/DESTINATION_NAME')
    args = parser.parse_args()
    print(json.dumps(migrate_project(args.source, args.destination, target=args.target, hard_limit=args.hard_limit, project_path=args.project_path), indent=2))
