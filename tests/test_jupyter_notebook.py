"""Execute the delivered e06 notebook and real widget callbacks in a kernel.

The hub/worker HTTP routes run through TestClient inside that kernel. Server
storage and the local project copy are temporary. RF misses are prohibited.
"""
import json
from pathlib import Path
import pytest
nbformat = pytest.importorskip('nbformat')
pytest.importorskip('nbclient')
pytest.importorskip('ipykernel')
from nbclient import NotebookClient


def example_notebook(tmp_path, project_name, files):
    root = Path(__file__).resolve().parents[1]
    path = root / 'examples_v2/notebooks' / f'{project_name}.ipynb'
    notebook = nbformat.read(path, as_version=4)
    bootstrap = '''
import sys, os, shutil
from pathlib import Path
import pytest
ROOT = Path(ROOT_VALUE)
TEST_ROOT = Path(TEST_ROOT_VALUE)
os.chdir(ROOT)
for path in [ROOT, ROOT/'tests', ROOT/'client_sdk_v2/src', ROOT/'client_sdk/src']:
    sys.path.insert(0, str(path))
from test_project_storage import storage, sdk_for
from test_project_runtime import runtime_session
import cisei_planning_sdk_v2
patches = pytest.MonkeyPatch()
storage_generator = storage.__wrapped__(TEST_ROOT, patches)
storage_values = next(storage_generator)
runtime_generator = runtime_session.__wrapped__(storage_values, patches)
store, api, runtime = next(runtime_generator)
workspace = TEST_ROOT/'workspace'
source = ROOT/'examples_v2/projects'/PROJECT_VALUE
destination = workspace/'projects'/source.name
destination.mkdir(parents=True)
for name in FILES_VALUE:
    shutil.copyfile(source/name, destination/name)
os.environ['CISEI_EXAMPLES_WORKSPACE'] = str(workspace)
patches.setattr(cisei_planning_sdk_v2, 'PlanningClient', lambda url, workspace, **kwargs: sdk_for(Path(workspace), api))
'''.replace('PROJECT_VALUE', repr(project_name)).replace('FILES_VALUE', repr(files)).replace('TEST_ROOT_VALUE', repr(str(tmp_path))).replace('ROOT_VALUE', repr(str(root)))
    notebook.cells.insert(0, nbformat.v4.new_code_cell(bootstrap))
    return notebook, path


def test_e06_notebook_propose_discard_apply_close(tmp_path):
    notebook, path = example_notebook(tmp_path, 'v2_e06_mesh_replanning',
        ['scenario.toml', 'nodes.csv', 'poles.csv', 'attached_equipment.csv', 'antenna_placements.toml', 'migration.zip'])
    notebook.cells[0].source += """
def no_rf(*args, **kwargs):
    raise AssertionError('The initial demo connection must reuse saved features')
patches.setattr(runtime, 'get_geo_pool', no_rf)
"""
    actions = '''
assert project is not None
assert control.last_error is None
assert len(runtime.feature_caches[project.project_id].records) == 8426
source_id, parent_id = 'AGU-S-GE-041:d0:i0', 'AGU-S-P7-001:d0:i0'
control.select(source_id, parent_id)
before = (project.path/'outputs/mesh_preparation.json').read_bytes()
control.buttons['Propose'].click()
assert control.last_error is None, repr(control.last_error)
assert control.proposal_id
assert len(control.last_view._payload['network']['nodes']) == 2
assert (project.path/'outputs/mesh_preparation.json').read_bytes() == before
control.buttons['Discard'].click()
assert control.last_error is None, repr(control.last_error)
assert not control.proposal_id
assert (project.path/'outputs/mesh_preparation.json').read_bytes() == before
control.select(source_id, parent_id)
control.buttons['Propose'].click()
assert control.last_error is None, repr(control.last_error)
assert control.proposal_id
control.buttons['Apply'].click()
assert control.last_error is None, repr(control.last_error)
assert not control.proposal_id
assert control.network_view.value
assert 'Applied.' in control.status.value
close_button, close_status = close_widget.children
close_button.click()
assert close_button.disabled, close_status.value
assert not (store.root/project.project_id).exists()
assert (project.path/'outputs/planning/checkpoint.json').exists()
print('PASS: restore, view, propose, discard, propose, apply, view and close; no RF misses.')
try:
    next(runtime_generator)
except StopIteration:
    pass
try:
    next(storage_generator)
except StopIteration:
    pass
patches.undo()
'''
    notebook.cells.append(nbformat.v4.new_code_cell(actions))
    failing_call = 'open_example("missing-project", workspace=TEST_ROOT / "missing-workspace")'
    metadata = {'tags': ['raises-exception']}
    notebook.cells.append(nbformat.v4.new_code_cell(
        'os.environ.pop("CISEI_NOTEBOOK_DEBUG", None)\n' + failing_call, metadata=metadata))
    notebook.cells.append(nbformat.v4.new_code_cell(
        'os.environ["CISEI_NOTEBOOK_DEBUG"] = "1"\n' + failing_call, metadata=metadata))
    NotebookClient(notebook, timeout=240, kernel_name='python3',
                   resources={'metadata': {'path': str(path.parent)}}).execute()
    normal, debug = notebook.cells[-2:]
    assert any('Check that the workspace' in output.get('text', '') for output in normal.outputs)
    assert not any(output.output_type == 'error' for output in normal.outputs)
    assert any(output.output_type == 'error' and output.ename == 'FileNotFoundError'
               for output in debug.outputs)
    nbformat.write(notebook, tmp_path / 'executed_e06.ipynb')


def test_lte_notebook_plans_and_inspects_links(tmp_path):
    notebook, path = example_notebook(tmp_path, 'v2_example_1_lte_planning', ['scenario.toml', 'nodes.csv'])
    notebook.cells[0].source += """
import types
class Geo:
    async def get_features(self, *args, **kwargs):
        return {'terrain_peak': {'vv_0': 0}, 'buildings': {'fresnel': 0, 'core': 0}}
async def geo_pool(**kwargs):
    return Geo()
patches.setattr(runtime, 'get_geo_pool', geo_pool)

inspected = []
class FeaturesNotebook:
    def __init__(self, url):
        self.client = self
    def link(self, tx, rx, **settings):
        inspected.append((tx, rx, settings))
    def link_profile(self):
        return {'profile': 'fixture'}
    def close_worker(self):
        inspected.append('closed')
features = types.ModuleType('cisei_features_sdk.notebook')
features.FeaturesNotebook = FeaturesNotebook
patches.setitem(sys.modules, 'cisei_features_sdk.notebook', features)
"""
    inspector_cell = next(i for i, cell in enumerate(notebook.cells)
                          if cell.cell_type == 'code' and 'inspector = CellLinkInspector(' in cell.source)
    notebook.cells.insert(inspector_cell, nbformat.v4.new_code_cell("""
from test_project_runtime import worker_disconnect
del candidates, solution
worker_disconnect(runtime)
assert project.activate()['checkpoint_restored']
"""))
    notebook.cells.append(nbformat.v4.new_code_cell("""
assert tuning['valid'] and tuning['rotation']
if any(row['applied'] for row in tuning['rotation']):
    assert (project.path / 'outputs/applied_antenna_placements.toml').is_file()
assert candidates['valid'] and candidates['candidate_edges'] and candidates['rpl_nodes']
assert metrics['valid'] and metrics['complete']
assert solution['valid'] and solution['planned_edges']
assert evaluation['valid'] and evaluation['quality_summary']
assert (project.path / 'result.json').is_file()
assert (project.path / 'evaluation.json').is_file()
assert (project.path / 'outputs/features/index.json').is_file()
from cisei_planning_sdk_v2.ui import EvaluationView, MetricsView
assert 'Link metrics' in MetricsView(project.path / 'result.json').to_html()
saved_evaluation = EvaluationView(project.path / 'evaluation.json').to_html()
assert 'Client service' in saved_evaluation and 'Cell load' in saved_evaluation

heights = {node['node_id']: node['mount_height_m'] for node in candidates['rpl_nodes']}
assert not project.cell.inspect_link('unknown', 'missing')['valid']
for group in ('Candidates', 'Selected'):
    inspector.group.value = group
    assert inspector.link.options
    inspector.link.value = inspector.link.options[0][1]
    inspector.inspect.click()
    assert inspector.status.value == 'Showing the selected link.'
    tx, rx, settings = inspected[-1]
    src, dst = inspector.link.value
    assert tx != rx and settings == {'tx_ha': heights[src], 'rx_ha': heights[dst], 'freq_mhz': 915.0}
inspector._close(None)
assert inspected[-1] == 'closed'
assert project.close()['deleted']
"""))
    NotebookClient(notebook, timeout=240, kernel_name='python3',
                   resources={'metadata': {'path': str(path.parent)}}).execute()
    for call in ('show_cell_metrics(metrics)', 'show_cell_evaluation(project, evaluation)'):
        cell = next(cell for cell in notebook.cells if cell.cell_type == 'code' and call in cell.source)
        assert any('text/html' in output.get('data', {}) for output in cell.outputs)
    assert all('application/json' not in output.get('data', {})
               for cell in notebook.cells for output in cell.get('outputs', []))
