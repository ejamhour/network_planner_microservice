"""Workspace workflow for fitting technology models from measured links.

Uses a separate copy of the raw-feature cache, enriched with measurements. This
module does not convert legacy data or own geographic extraction sessions.
"""
from __future__ import annotations

from pathlib import Path
import hashlib
import json
import math
from tempfile import NamedTemporaryFile


def _save(path, value):
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(text + "\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path


class Calibration:
    def __init__(self, path, recipe):
        self.path = path
        self.recipe = recipe
        self.features_path = path / "features.json"
        self.measurements_path = path / "measurements.json"
        self.enriched_features_path = self.data_path = path / "enriched_features.json"
        self.model_path = path / "model.json"
        self.metric_path = path / "metric.toml"

    def _records(self):
        from cisei_lib.rf.rssi_model import filter_records_by_many
        from .baseline_features import training_records
        if not self.enriched_features_path.exists():
            raise ValueError("Missing enriched_features.json; call enrich_features() first")
        records = training_records(json.loads(self.enriched_features_path.read_text(encoding="utf-8")))
        selected = filter_records_by_many(records, self.recipe.get("filters", []))
        return records, selected

    def enrich_features(self):
        from .baseline_features import enrich_cache
        document = json.loads(self.features_path.read_bytes())
        measurements = json.loads(self.measurements_path.read_bytes())
        enriched, report = enrich_cache(document, measurements)
        _save(self.enriched_features_path, enriched)
        return report

    def train(self):
        """Fit configured stages, then atomically save the final model and report."""
        from cisei_lib.rf.rssi_model import fit_expression_model, filter_records_by_many, evaluate_model
        records, selected = self._records()
        models, reports = {}, []
        stages = self.recipe.get("stages", [])
        if not stages:
            raise ValueError("Baseline recipe requires training stages")
        for stage in stages:
            name = stage["name"]
            if name in models:
                raise ValueError(f"Duplicate stage: {name}")
            settings = dict(stage["fit"])
            for key in ("fixed_coeffs", "learned_priors"):
                settings[key] = {
                    term: (models[value.split(".")[0]].learned_coeffs[value.split(".")[1]]
                           if isinstance(value, str) else value)
                    for term, value in settings.get(key, {}).items()
                }
            for key in ("max_iter", "lr", "tol"):
                value = settings.get(key, {"max_iter": 5000, "lr": .05, "tol": 1e-7}[key])
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                    raise ValueError(f"{key} must be positive and finite")
            if not isinstance(settings.get("max_iter", 5000), int):
                raise ValueError("max_iter must be an integer")
            subset = filter_records_by_many(selected, stage.get("filters", []))
            target = settings.get("y_expr", "measures.rssi")
            from cisei_lib.rf.rssi_model import eval_expr
            if not any(eval_expr(row, target) is not None for row in subset):
                raise ValueError(f"Stage {name}: no usable measurements for {target} after filtering")
            model = fit_expression_model(subset, **settings)
            models[name] = model
            reports.append({"name": name, "training": model.training_info,
                            "coefficients": model.learned_coeffs,
                            "evaluation": evaluate_model(model, subset)})
        model = models[stages[-1]["name"]]
        model.quantity = self._quantity(model.y_expr, model.quantity)
        report = {"quantity": model.quantity, "input_records": len(records), "selected_records": len(selected),
                  "feature_entries": len(json.loads(self.enriched_features_path.read_text(encoding="utf-8"))["entries"]),
                  "data_sha256": hashlib.sha256(self.data_path.read_bytes()).hexdigest(),
                  "stages": reports, "model": self.recipe["model"]}
        _save(self.model_path, model.to_dict())
        report["model_sha256"] = hashlib.sha256(self.model_path.read_bytes()).hexdigest()
        _save(self.path / "training_result.json", report)
        return report

    def _quantity(self, target, saved=None):
        metadata = self.recipe.get("quantity", {})
        if not isinstance(metadata, dict) or set(metadata) - {"target", "unit", "better"}:
            raise ValueError("Invalid quantity metadata")
        if metadata.get("target", target) != target:
            raise ValueError("Recipe quantity target disagrees with y_expr")
        if saved is not None:
            if any(saved[key] != value for key, value in metadata.items()):
                raise ValueError("Recipe quantity conflicts with saved model")
            return saved
        rssi = target == "measures.rssi"
        unit = metadata.get("unit", "dBm" if rssi else "")
        better = metadata.get("better", "higher")
        if not isinstance(unit, str) or better not in ("higher", "lower"):
            raise ValueError("Expected a string unit and better = higher or lower")
        return dict(target=target, unit=unit, better=better)

    def evaluate(self, *, threshold, save=True):
        from cisei_lib.rf.rssi_model import ExpressionModel, eval_expr, evaluate_model
        if threshold is None:
            raise ValueError("Provide a measurement threshold")
        _, records = self._records()
        model = ExpressionModel.load(self.model_path)
        quantity = self._quantity(model.y_expr, model.quantity)
        higher = quantity["better"] == "higher"
        links = []
        counts = dict(investigate=0, satisfactory=0, measured_satisfactory=0, review_design=0)
        for index, record in enumerate(records):
            predicted = model.predict(record)
            measured = eval_expr(record, model.y_expr)
            if predicted is None or measured is None:
                continue
            predicted_ok = predicted >= threshold if higher else predicted <= threshold
            measured_ok = measured >= threshold if higher else measured <= threshold
            if predicted_ok:
                category = "satisfactory" if measured_ok else "investigate"
            else:
                category = "measured_satisfactory" if measured_ok else "review_design"
            counts[category] += 1
            links.append({"index": index, "id": record["id"], "link_id": record.get("link_id"), "tx": record.get("tx", {}).get("name", ""),
                          "rx": record.get("rx", {}).get("name", ""),
                          "predicted": predicted, "measured": measured,
                          "residual": measured - predicted, "category": category,
                          "explanation": model.explain(record)})
        if not links:
            raise ValueError(f"No usable predictions for {model.y_expr}")
        report = {"summary": evaluate_model(model, records),
                  "selected_records": len(records), "excluded_predictions": len(records)-len(links),
                  "categories": counts, "links": links,
                  "data_sha256": hashlib.sha256(self.data_path.read_bytes()).hexdigest(),
                  "model_sha256": hashlib.sha256(self.model_path.read_bytes()).hexdigest()}
        if quantity == {"target": "measures.rssi", "unit": "dBm", "better": "higher"}:
            report["threshold_dbm"] = threshold
        else:
            report.update(threshold=threshold, quantity=quantity)
        if save:
            _save(self.path / "evaluation.json", report)
        return report

    def export_metric(self, *, threshold, units_per_cost):
        from cisei_lib.rf.rssi_model import ExpressionModel
        import tomlkit
        if threshold is None or units_per_cost <= 0:
            raise ValueError("Provide a threshold and a positive cost scale")
        model = ExpressionModel.load(self.model_path)
        quantity = self._quantity(model.y_expr, model.quantity)
        terms = [repr(model.intercept)]
        for expressions, coefficients in ((model.fixed_terms, model.fixed_coeffs),
                                           (model.learned_terms, model.learned_coeffs)):
            for name, expression in expressions.items():
                # The example's math.log10 is log10 in the metric compiler.
                expression = expression.replace("math.log10(", "log10(")
                if "math." in expression or "np." in expression:
                    raise ValueError("Metric export supports arithmetic expressions and math.log10; rewrite other math/np functions for the metric compiler")
                terms.append(f"({coefficients.get(name, 1.0 if expressions is model.fixed_terms else 0.0)!r}) * ({expression})")
        legacy = quantity == {"target": "measures.rssi", "unit": "dBm", "better": "higher"}
        prediction, required, scale = (("predicted_rssi_dbm", "required_rssi_dbm", "db_per_cost")
                                       if legacy else ("predicted_value", "threshold", "units_per_cost"))
        sign = "-" if quantity["better"] == "higher" else "+"
        spec = {"version": 1, "result": "metric", "expressions": {
            prediction: " + ".join(terms),
            "metric": f"max(1.0, 2.0 {sign} ({prediction} - params.{required}) / params.{scale})"},
            "parameters": {required: float(threshold), scale: float(units_per_cost)}}
        from cisei_lib.planners.shared.metric_compiler import compile_metric_spec
        compile_metric_spec(tomlkit.dumps(spec))
        self.metric_path.parent.mkdir(parents=True, exist_ok=True)
        self.metric_path.write_text(tomlkit.dumps(spec), encoding="utf-8")
        return self.metric_path

    def divergent_links(self, *, min_abs_error_db, direction, limit):
        error = min_abs_error_db
        if error < 0:
            raise ValueError("Minimum absolute error must be nonnegative")
        if direction not in {"both", "below_expected", "above_expected"}:
            raise ValueError("Unknown residual direction")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("Limit must be a positive integer")
        report = json.loads((self.path / "evaluation.json").read_text(encoding="utf-8"))
        self._check_result(report)
        _, records = self._records()
        selected = [row for row in report["links"] if abs(row["residual"]) >= error
                    and (direction == "both" or (row["residual"] < 0 if direction == "below_expected"
                                                 else row["residual"] > 0))]
        selected.sort(key=lambda row: (-abs(row["residual"]), row["index"]))
        edges = [{**row, "src": f"measured_{row['index']}:tx",
                  "dst": f"measured_{row['index']}:rx", "src_site": row["tx"],
                  "dst_site": row["rx"], "record": records[row["index"]]}
                 for row in selected[:limit]]
        for edge in edges:
            edge["unit"] = report.get("quantity", {}).get("unit", "dBm")
        return edges

    def _check_result(self, report):
        if report.get("data_sha256") != hashlib.sha256(self.data_path.read_bytes()).hexdigest():
            raise ValueError("Measured data changed; rerun training or evaluation before displaying results")
        if report.get("model_sha256") != hashlib.sha256(self.model_path.read_bytes()).hexdigest():
            raise ValueError("Model changed; rerun training or evaluation before displaying results")
