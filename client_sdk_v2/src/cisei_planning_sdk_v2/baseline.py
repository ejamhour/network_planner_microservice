"""File transport for independent Network calibration studies."""
import hashlib
import json
from pathlib import Path
from .artifacts import write_json_artifact, write_text_artifact
from .output_delivery import _destination


class BaselineProject:
    def __init__(self, client, folder):
        self.client = client
        self.path = folder = Path(folder).expanduser().resolve()
        self.recipe = json.loads((folder / "baseline.json").read_bytes())
        self.files = {name: _destination(folder, self.recipe[key]) for key, name in (
            ("data", "features.json"), ("measurements", "measurements.json"),
            ("enriched", "enriched_features.json"), ("model", "model.json"), ("metric", "metric.toml"))}
        for name in ("training_result.json", "evaluation.json", "baseline.json", "evaluation.html", "training.html"):
            self.files[name] = _destination(folder, name)
        if len(set(self.files.values())) != len(self.files):
            raise ValueError("Calibration files must be distinct")

    def _request(self, action, inputs, output=None, *, extra_files=None, **options):
        files = {name: self.files[name].read_bytes().decode("utf8") for name in inputs}
        files.update(extra_files or {})
        response = self.client.session.post(self.client.base_url + "/calibration/" + action,
            json=dict(recipe=self.recipe, files=files, **options), timeout=self.client.timeout)
        if response.status_code == 422:
            raise ValueError(response.json()["detail"])
        response.raise_for_status()
        data = response.json()
        if output:
            write_text_artifact(self.files[output], data["artifact"])
        return data["report"]

    def enrich_features(self):
        return self._request("enrich", ["features.json", "measurements.json"], "enriched_features.json")

    def train(self):
        report = self._request("train", ["enriched_features.json"], "model.json")
        write_json_artifact(self.files["training_result.json"], report)
        return report

    def evaluate(self, *, threshold=None, rssi_threshold_dbm=None):
        return self._request("evaluate", ["enriched_features.json", "model.json"], "evaluation.json",
                             threshold=threshold, rssi_threshold_dbm=rssi_threshold_dbm)

    def export_metric(self, *, threshold=None, units_per_cost=None, required_rssi_dbm=None, db_per_cost=10.0):
        self._request("export", ["model.json"], "metric.toml",
                      threshold=threshold, units_per_cost=units_per_cost,
                      required_rssi_dbm=required_rssi_dbm, db_per_cost=db_per_cost)
        return self.files["metric.toml"]

    def show_training(self):
        from .ui.baseline_view import training_view
        return self._show(training_view, "training_result.json", "training.html")

    def show_evaluation(self):
        from .ui.baseline_view import evaluation_view
        return self._show(evaluation_view, "evaluation.json", "evaluation.html")

    def _show(self, render, name, filename):
        from IPython.display import HTML
        report = json.loads(self.files[name].read_bytes())
        for key, filename_in in (("model_sha256", "model.json"), ("data_sha256", "enriched_features.json")):
            if report[key] != hashlib.sha256(self.files[filename_in].read_bytes()).hexdigest():
                raise ValueError("The calibration inputs changed. Regenerate the report.")
        html = render(report)
        write_text_artifact(_destination(self.path, filename), html)
        return HTML(html)

    def inspect_divergent_links(self, geo=None, *, freq_mhz, minimum_height_m=None,
                                min_abs_error=None, min_abs_error_db=10.0, direction="both", limit=50):
        from .jupyter.baseline_inspection import BaselineInspectionPanel
        edges = self._request("inspect", ["enriched_features.json", "model.json", "evaluation.json"],
                              min_abs_error=min_abs_error, min_abs_error_db=min_abs_error_db, direction=direction, limit=limit)
        panel = BaselineInspectionPanel(geo, edges, freq_mhz=freq_mhz, minimum_height_m=minimum_height_m,
                                        context=self.client.context if geo is None else None)
        panel.show()
        return panel


class InstalledDiagnosis(BaselineProject):
    """Transport solved Graph artifacts to Network and display its diagnosis."""

    def __init__(self, project):
        super().__init__(project._client, project.path)
        for name in ("result.json", "compiled_scenario.json", "outputs/features/index.json"):
            path = _destination(self.path, name)
            if path in self.files.values():
                raise ValueError("Calibration files must be separate from Graph artifacts")
            self.files[name] = path

    def diagnose(self, *, threshold):
        index = json.loads(self.files["outputs/features/index.json"].read_bytes())
        cache = {"format": "cisei-feature-cache", "version": 1, "entries": []}
        for item in index["chunks"]:
            name = item["path"]
            if not name.startswith("outputs/features/") or not name.endswith(".json"):
                raise ValueError("Invalid feature chunk path")
            chunk = json.loads(_destination(self.path, name).read_bytes())
            if (chunk["generation"] != index["generation"] or chunk["start"] != len(cache["entries"])
                    or chunk["stop"] != chunk["start"] + len(chunk["entries"])):
                raise ValueError("Inconsistent feature checkpoint")
            cache["entries"].extend(chunk["entries"])
        if len(cache["entries"]) != index["entry_count"]:
            raise ValueError("Incomplete feature checkpoint")
        report = self._request("diagnose", ["result.json", "compiled_scenario.json", "measurements.json", "model.json"],
                               "enriched_features.json", extra_files={"features.json": json.dumps(cache)},
                               threshold=threshold)
        write_json_artifact(self.files["evaluation.json"], report)
        return report

    def show_topology(self, *, layout="topology"):
        from .ui import VisNetworkView
        report = json.loads(self.files["evaluation.json"].read_bytes())
        diagnosis = report["installed"]
        for filename, key in (("result.json", "result_sha256"), ("measurements.json", "measurements_sha256"),
                              ("model.json", "model_sha256"), ("enriched_features.json", "data_sha256")):
            expected = diagnosis[key] if key in diagnosis else report[key]
            if hashlib.sha256(self.files[filename].read_bytes()).hexdigest() != expected:
                raise ValueError(f"{filename} changed. Run diagnosis again.")
        view = VisNetworkView(self.files["result.json"], title="Diagnóstico dos enlaces instalados", layout=layout)
        network = view._payload["network"]
        network["diagnosis"] = diagnosis
        kinds = {frozenset((e["src"], e["dst"])): e["kind"] for e in network["candidates"]}
        for edge in network["edges"]:
            edge["kind"] = kinds[frozenset((edge["src"], edge["dst"]))]
        return view

    def _review(self, **options):
        report = json.loads(self.files["evaluation.json"].read_bytes())
        for name, expected in (("measurements.json", report["installed"]["measurements_sha256"]),
                               ("model.json", report["model_sha256"]),
                               ("enriched_features.json", report["data_sha256"])):
            if hashlib.sha256(self.files[name].read_bytes()).hexdigest() != expected:
                raise ValueError(f"{name} changed. Run diagnosis again.")
        response = self.client.session.post(self.client.base_url + "/calibration/reconfiguration",
            json=dict(project=self.path.name, result=self.files["result.json"].read_bytes().decode(),
                      evaluation=json.dumps(report), **options), timeout=self.client.timeout)
        if response.status_code == 422:
            raise ValueError(response.json()["detail"])
        response.raise_for_status()
        return response.json()

    def preview_reconfiguration(self, requests, *, repeater_devices=(), connectivity=None):
        return self._review(requests=requests, repeater_devices=list(repeater_devices), connectivity=connectivity)

    def confirm_reconfiguration(self, requests, preview, *, repeater_devices=()):
        report = self._review(requests=requests, repeater_devices=list(repeater_devices),
                              connectivity=preview.get("connectivity"),
                              expected_source=preview["source"], confirm=True)
        if report["impact"] != preview["impact"] or report.get("connectivity") != preview.get("connectivity"):
            raise ValueError("Selection changed. Review the preview again.")
        write_json_artifact(_destination(self.path, "reconfiguration.json"), report["document"])
        return report["document"]

    def load_reconfiguration(self):
        path = _destination(self.path, "reconfiguration.json")
        if not path.exists():
            return None
        return self._review(saved=json.loads(path.read_bytes()))["document"]

    def review_reconfiguration(self, *, layout="rank", connectivity=None):
        """Omit connectivity to inherit the source rules. Pass [] to clear them."""
        from .jupyter.reconfiguration import ReconfigurationPanel
        panel = ReconfigurationPanel(self, layout, connectivity=connectivity)
        panel.show()
        return panel
