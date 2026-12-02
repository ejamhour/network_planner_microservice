"""Phase-2-only notebook sessions must not display expected SDK tracebacks."""
import pytest


def test_offline_authoring_uses_message_only_before_any_project_open():
    nbformat=pytest.importorskip('nbformat')
    NotebookClient=pytest.importorskip('nbclient').NotebookClient
    setup='''
from pathlib import Path
import tempfile, os
from cisei_planning_sdk_v2.authoring import prepare_derived_project
from cisei_planning_sdk_v2.jupyter import show_replacement_rules
root=Path(tempfile.mkdtemp(prefix='notebook-feedback-'))
source=root/'source';source.mkdir()
destination=root/'destination';destination.mkdir();(destination/'existing.txt').write_text('preserve')
recipe=root/'extension.toml';recipe.write_text('')
'''
    error='prepare_derived_project(source, destination, recipe=recipe)'
    n=nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell(setup),
        nbformat.v4.new_code_cell(error),
        nbformat.v4.new_code_cell('os.environ["CISEI_NOTEBOOK_DEBUG"]="1"\n'+error),
        nbformat.v4.new_code_cell('os.environ.pop("CISEI_NOTEBOOK_DEBUG")\n1 / 0')])
    executed=NotebookClient(n,timeout=45,kernel_name='python3',allow_errors=True).execute()
    normal=executed.cells[1].outputs
    assert [o.output_type for o in normal]==['stream']
    assert normal[0].text.startswith('Phase 2 is already prepared')
    assert 'Skip preparation' in normal[0].text
    assert 'FileExistsError' not in normal[0].text and 'Traceback' not in normal[0].text
    assert any(o.output_type=='error' and o.get('traceback') for o in executed.cells[2].outputs)
    assert any(o.output_type=='error' and o.ename=='ZeroDivisionError' for o in executed.cells[3].outputs)
