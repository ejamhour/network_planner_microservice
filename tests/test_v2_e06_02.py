"""Mesh parent previews must leave the solved project intact."""
from test_project_storage import storage
from test_project_runtime import runtime_session
from test_project_mesh import mesh_project, prepare


def test_parent_previews_are_independent(mesh_project):
    _, _, runtime, project, _ = mesh_project
    costs = prepare(project)
    runtime.project_equipment = [
        dict(equipment_id=node, equipment_type="DA", device_id=f"{node}:d0", traffic_units=12)
        for node in ("a", "b")
    ]
    mesh = project.mesh
    assert mesh.compute_metrics(edge_metrics=costs)["complete"]
    assert mesh.solve(parent_set_size=3)["valid"]
    operations = project.status()["operations"]
    assert operations["mesh.optimize_parents"]["ready"]
    assert "graph.optimize_parents" not in operations
    before = (project.path / "result.json").read_bytes()
    original = mesh.get_solution()["planned_nodes"]
    for path, network in [("hop_count_path", "default_network"),
                          ("max_load_weighted_path", "max_path_network"),
                          ("max_load_weighted_path", "congested_links_network")]:
        preview = mesh.optimize_parents(path_metric=path, network_metric=network)
        assert preview["valid"], preview
        assert preview["optimized"]["network_score"] <= preview["baseline"]["network_score"]
        from cisei_planning_sdk_v2.ui import PathEvaluationView
        evaluation = preview["network_evaluation"]
        assert evaluation["network_score"] == preview["optimized"]["network_score"]
        assert evaluation["path_rows"] and evaluation["link_rows"]
        html = PathEvaluationView(preview).to_html()
        assert "Paths limited" in html and "Bottleneck link" in html
        assert preview["network"]["planned_nodes"]
        assert mesh.get_solution()["planned_nodes"] == original
    assert not mesh.optimize_parents(path_metric="missing_metric", network_metric="default_network")["valid"]
    assert (project.path / "result.json").read_bytes() == before


def test_e06_02_continues_e06_01_with_sdk_calls_only():
    import ast
    import json
    from pathlib import Path

    notebooks = Path(__file__).resolve().parents[1] / "examples_v2" / "notebooks"
    notebook = json.loads((notebooks / "v2_e06_02_agu_selecao_de_pais.ipynb").read_text(encoding="utf8"))
    calls = []
    for cell in notebook["cells"]:
        if cell["cell_type"] != "code":
            continue
        for stmt in ast.parse("".join(cell["source"])).body:
            if isinstance(stmt, ast.ImportFrom):
                assert stmt.module in {"cisei_planning_sdk_v2", "cisei_planning_sdk_v2.jupyter", "cisei_planning_sdk_v2.ui"}
                continue
            assert isinstance(stmt, (ast.Assign, ast.Expr))
            call = stmt.value
            assert isinstance(call, ast.Call)
            assert all(isinstance(arg, (ast.Name, ast.Constant))
                       for arg in [*call.args, *(kw.value for kw in call.keywords)])
            calls.append(ast.unparse(call))
    assert calls[0].startswith("configure_context(")
    assert calls[1:7] == ["PlanningClient(workspace='..')",
                          "client.open_project('../projects/v2_e06_agu_redesign')",
                          "project.sync()", "project.validate(raise_on_error=True)",
                          "project.restore(require_planning=True)", "project.activate(raise_on_error=True)"]
    assert calls[7].startswith("project.mesh.solve(")
    assert sum(call.startswith("project.mesh.optimize_parents(") for call in calls) == 2
    assert calls[-1] == "project.close()"

    assert sum("max_path_network" in call for call in calls) == 2
    assert "PathEvaluationView(peak)" in calls


def test_shared_bottleneck_and_ties():
    from app.project_runtime.path_evaluation import _evaluation
    result = {"planned_nodes": [dict(node_id=i, parent=p) for i, p in
                                [("a", "r"), ("b", "r"), ("r", "root")]]}
    equipment = [dict(device_id=i, traffic_units=u) for i, u in [("a", 1), ("a", 2), ("b", 3)]]
    def segment(cost, load):
        return dict(segment_metric=cost, load=[dict(carga=load)])
    paths = [dict(node_id=i, device_id=i, score=6, segments=[segment(cost, 3), segment(1, 6)])
             for i, cost in [("a", 2), ("b", 1)]]
    report = _evaluation(result, equipment, paths, "max_load_weighted_path", "max_path_network", 6)
    a, b = report["path_rows"]
    assert (a["devices"], a["local_load"], a["bottleneck"]) == (2, 3, "a → r")
    assert b["bottleneck"] == "r → root"
    links = {row["source"]: row for row in report["link_rows"]}
    assert (links["r"]["limited"], links["r"]["crossing"], links["r"]["load"]) == (2, 2, 6)
    assert links["a"]["limited"] == 1 and links["b"]["limited"] == 0
