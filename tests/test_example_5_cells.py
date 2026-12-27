"""Example 5.1 demonstrates SDK calls only."""
import ast
import json
from pathlib import Path


def test_antenna_notebook_uses_sdk_calls_only():
    directory = Path(__file__).resolve().parents[1] / "examples_v2/notebooks"
    notebook = directory / "v2_example_5_1_agu_orientacao_cells.ipynb"
    assert not (directory / "v2_example_5_1_agu_orientacao.ipynb").exists()
    for cell in json.loads(notebook.read_bytes())["cells"]:
        if cell["cell_type"] != "code":
            continue
        tree = ast.parse("".join(cell["source"]))
        for statement in tree.body:
            if isinstance(statement, ast.ImportFrom):
                assert statement.module.split(".")[0] == "cisei_planning_sdk_v2"
            else:
                assert isinstance(statement, (ast.Assign, ast.Expr))
        assert not any(isinstance(n, (ast.Lambda, ast.comprehension, ast.NamedExpr))
                       for n in ast.walk(tree))
