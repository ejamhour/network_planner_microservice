"""Small descriptor indexes preserve immutable-publication and recovery guarantees."""
from uuid import uuid4
import pytest
from cisei_lib.project_io.operation_outputs import OperationOutputs
from cisei_lib.project_io.operation_execution import OperationExecution
from test_operation_outputs import transport


def publication(outputs, *, operation_id=None, contents='first'):
    target = outputs.folder / 'outputs/part.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(contents)
    return outputs.publish(operation_id or uuid4().hex, {'kind':'test'}, {'valid':True,'large':'x'*100000},
        [('outputs/part.json','feature_cache','application/json')], input_revision=1,
        input_hash='a'*64, checkpoint_keys=['features'])


def test_indexed_reads_do_not_decode_result_reports(transport, monkeypatch):
    store, identity, _ = transport
    outputs = OperationOutputs(store, identity)
    result = publication(outputs)
    descriptor = result['outputs']['files'][0]
    import cisei_lib.project_io.operation_outputs as module
    loads = module.json.loads
    def small_only(value, *args, **kwargs):
        assert len(value) < 10000, 'File lookup decoded a full operation report'
        return loads(value, *args, **kwargs)
    monkeypatch.setattr(module.json, 'loads', small_only)
    monkeypatch.setattr(outputs, 'recover', lambda *a: pytest.fail('download must use descriptor index'))
    path, actual = outputs.download(result['outputs']['operation_id'], descriptor['path'])
    assert path.read_text() == 'first' and actual == descriptor
    assert outputs.file_version(descriptor['path'], descriptor['sha256']) == descriptor
    assert outputs.checkpoint_manifest('features')['outputs'] == result['outputs']


def test_existing_journal_is_backfilled_once_and_retains_exact_versions(transport, monkeypatch):
    store, identity, _ = transport
    outputs = OperationOutputs(store, identity)
    first = publication(outputs)
    second = publication(outputs, contents='second')
    with outputs._connection() as db:
        db.execute('DROP TABLE publication_files')
        db.execute('DROP TABLE publication_manifests')
    # Migration reads only $.outputs via SQLite JSON, not the large data payload.
    import cisei_lib.project_io.operation_outputs as module
    loads = module.json.loads
    def small_only(value, *args, **kwargs):
        assert len(value) < 10000
        return loads(value, *args, **kwargs)
    monkeypatch.setattr(module.json, 'loads', small_only)
    one = first['outputs']['files'][0]
    assert outputs.download(first['outputs']['operation_id'], one['path'])[0].read_text() == 'first'
    assert outputs.file_version(one['path'], one['sha256']) == one
    assert outputs.checkpoint_manifest('features')['outputs'] == second['outputs']
    with outputs._connection() as db:
        assert db.execute('SELECT count(*) FROM publication_manifests').fetchone()[0] == 2
        assert db.execute('SELECT count(*) FROM publication_files').fetchone()[0] == 2


def test_index_failure_rolls_back_publication_and_checkpoint(transport, monkeypatch):
    store, identity, _ = transport
    outputs = OperationOutputs(store, identity)
    result = publication(outputs)
    before = result['outputs']['operation_id']
    original = outputs._write_file_index
    def fail(connection, inventory):
        original(connection, inventory)
        raise OSError('index failure')
    monkeypatch.setattr(outputs, '_write_file_index', fail)
    with pytest.raises(OSError, match='index failure'):
        publication(outputs, contents='uncommitted')
    with outputs._connection() as db:
        assert db.execute('SELECT count(*) FROM publications').fetchone()[0] == 1
        assert db.execute('SELECT count(*) FROM publication_manifests').fetchone()[0] == 1
        assert db.execute('SELECT operation_id FROM checkpoints WHERE name="features"').fetchone()[0] == before


def test_reconcile_skips_published_but_checks_unpublished_reservations(transport, monkeypatch):
    store, identity, _ = transport
    outputs = OperationOutputs(store, identity)
    operation = OperationExecution(outputs)
    completed, unfinished = uuid4().hex, uuid4().hex
    operation.begin(completed, {'mesh_job':True})
    publication(outputs, operation_id=completed)
    operation.begin(unfinished, {'mesh_job':True})
    seen = []
    monkeypatch.setattr(operation, 'status', lambda operation_id: seen.append(operation_id))
    operation.reconcile_background()
    assert seen == [unfinished]
