"""Regression tests for project creation and component reconnection."""
import csv
from io import StringIO
import json
from pathlib import Path
import unittest

import tomlkit

from app.calibration.reconfiguration import Review, review
from app.calibration.reconfigured_project import Creation, create_inputs
from cisei_lib.planners import MeshPlanner, PlanningScenario


class ProjectCreationTests(unittest.TestCase):
    def setUp(self):
        source = Path(__file__).resolve().parents[1] / "examples_v2/projects/v2_e13_01_diagnostico_agu"
        self.body = Creation(project=source.name, compiled=(source / "compiled_scenario.json").read_bytes().decode(),
                             result=(source / "result.json").read_bytes().decode(),
                             evaluation=(source / "evaluation.json").read_bytes().decode(),
                             selection={}, include_poles=True)
        self.decision = Review(project=source.name, result=self.body.result, evaluation=self.body.evaluation)
        preview = review(self.decision)
        self.decision.expected_source = preview["source"]
        self.decision.requests = [dict(link_id=k, mode="link") for k in preview["suggestions"]]
        self.decision.confirm = True
        self.original = json.loads(self.body.result)

    def generate(self):
        self.body.selection = review(self.decision)["document"]
        generated = create_inputs(self.body)
        files = generated["files"]
        config = tomlkit.parse(files["scenario.toml"]).unwrap()
        rows = list(csv.DictReader(StringIO(files["nodes.csv"])))
        self.assertEqual(list(csv.DictReader(StringIO(files["attached_equipment.csv"]))),
                         self.original["attached_equipment"])
        self.assertEqual(config["files"]["poles"], "poles.csv")
        return config, rows

    def test_installed_forest_reconnects_as_components(self):
        config, rows = self.generate()
        for k in ("files", "instances", "attachments", "mesh"):
            config.pop(k, None)
        net = config.pop("net")
        sc = PlanningScenario.from_config_dict(config)
        sc.add_node_instances(rows, profile_column="device_profile")
        expanded = sc.to_config_dict(include_sites=True)
        expanded["net"] = net
        planner = MeshPlanner(PlanningScenario.from_config_dict(expanded), geo=None, preserve_planned_links=True)
        protected = set(planner.protected_edges)
        self.assertEqual(len(protected), 60)
        for e in self.original["metric_edges"]:
            if e["link_id"] not in self.body.selection["remove_links"]:
                planner._remember(e["src"], e["dst"], e["metric"])
        served = planner._solve()
        self.assertEqual(len(served), 56)
        # Controlled bridge costs test tree traversal independently of terrain.
        for _ in range(4):
            src = next(n for n in planner.graph.rpl_nodes if n.node_id not in served)
            dst = planner._destinations(src, served)[0]
            planner._remember(src.node_id, dst.node_id, 1.5)
            served = planner._solve()
        self.assertEqual(len(served), 65)
        self.assertTrue(protected <= planner.metrics.keys())

    def test_subtree_only_deletes_selected_repeaters(self):
        self.decision.requests = [dict(link_id=next(e["link_id"] for e in self.original["candidate_edges"]
                                                   if e["dst_site"] == "AGU-S-GE-004"), mode="subtree")]
        impact = review(self.decision)["impact"]
        device = impact["eligible_repeater_devices"][0]
        self.decision.repeater_devices = [device]
        config, rows = self.generate()
        self.assertEqual(len(rows), 64)
        self.assertNotIn(device, {r["site_id"] + ":d0" for r in rows})
        self.assertEqual({e["link_id"] for e in config["net"]["candidate_edges"]},
                         set(impact["preserved_links"]))
        self.decision.repeater_devices = impact["protected_devices"][:1]
        with self.assertRaisesRegex(ValueError, "unprotected"):
            self.generate()

    def test_stale_or_tampered_decision(self):
        self.body.selection = review(self.decision)["document"]
        self.body.selection["remove_links"].pop()
        with self.assertRaisesRegex(ValueError, "Saved decision"):
            create_inputs(self.body)
        self.body.selection = review(self.decision)["document"]
        self.body.compiled += " "
        with self.assertRaisesRegex(ValueError, "Compiled scenario"):
            create_inputs(self.body)

    def test_optional_connectivity(self):
        from hashlib import sha256
        inherited = [dict(kind="rf", tech="ge_mesh", degree=1)]
        replacement = [dict(kind="rf", tech="ge_mesh", source="any", destination="any", degree=3)]
        compiled = json.loads(self.body.compiled)
        compiled["net"]["connectivity"] = inherited
        self.body.compiled = json.dumps(compiled)
        result = json.loads(self.body.result)
        result["project_run"]["parameters"]["compiled_sha256"] = sha256(self.body.compiled.encode()).hexdigest()
        self.body.result = self.decision.result = json.dumps(result)
        evaluation = json.loads(self.body.evaluation)
        evaluation["installed"]["result_sha256"] = sha256(self.body.result.encode()).hexdigest()
        self.body.evaluation = self.decision.evaluation = json.dumps(evaluation)
        for rules in (None, [], replacement):
            self.decision.connectivity = rules
            config, _ = self.generate()
            self.assertEqual("connectivity" in self.body.selection, rules is not None)
            self.assertEqual(config["net"]["connectivity"], inherited if rules is None else rules)
            self.assertEqual(len(config["net"]["candidate_edges"]), 60)

    def test_invalid_connectivity_is_rejected_on_review_and_load(self):
        self.body.selection = review(self.decision)["document"]
        for rules in ([{"tech":"ge_mesh", "degree":-1}], [{"kind":"rf"}], [{"kind":"other"}]):
            self.decision.connectivity = rules
            with self.assertRaisesRegex(ValueError, "connectivity"):
                review(self.decision)
            self.body.selection["connectivity"] = rules
            with self.assertRaisesRegex(ValueError, "connectivity"):
                create_inputs(self.body)
