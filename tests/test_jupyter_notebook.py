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
patches.setattr(cisei_planning_sdk_v2, 'PlanningClient', lambda workspace, **kwargs: sdk_for(Path(workspace).resolve(), api))
os.chdir(workspace/'projects')
'''.replace('PROJECT_VALUE', repr(project_name)).replace('FILES_VALUE', repr(files)).replace('TEST_ROOT_VALUE', repr(str(tmp_path))).replace('ROOT_VALUE', repr(str(root)))
    notebook.cells.insert(0, nbformat.v4.new_code_cell(bootstrap))
    return notebook, path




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
    def __init__(self, url, *, timeout):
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
    close_cell = next(i for i, cell in enumerate(notebook.cells)
                      if cell.cell_type == "code" and "project.close()" in cell.source)
    notebook.cells.insert(close_cell, nbformat.v4.new_code_cell("""
from cisei_planning_sdk_v2.jupyter import show_cell_evaluation
evaluation = project.cell.evaluate(rank_threshold=2)
show_cell_evaluation(project, evaluation)
"""))
    notebook.cells.insert(close_cell + 1, nbformat.v4.new_code_cell("""
assert tuning['valid'] and tuning['rotation']
if any(row['applied'] for row in tuning['rotation']):
    assert (project.path / tuning['placement_layer']).is_file()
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

"""))
    NotebookClient(notebook, timeout=240, kernel_name='python3',
                   resources={'metadata': {'path': str(path.parent)}}).execute()
    for call in ('show_cell_metrics(metrics)', 'show_cell_evaluation(project, evaluation)'):
        cell = next(cell for cell in notebook.cells if cell.cell_type == 'code' and call in cell.source)
        if call == "show_cell_metrics(metrics)":
            assert any("Candidate graph updated:" in output.get("text", "") for output in cell.outputs)
        else:
            assert any('text/html' in output.get('data', {}) for output in cell.outputs)
    assert all('application/json' not in output.get('data', {})
               for cell in notebook.cells for output in cell.get('outputs', []))
