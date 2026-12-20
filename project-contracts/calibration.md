# Independent measurement calibration

The Network hub mounts app.calibration at /calibration. Calls are stateless.
Each POST takes recipe (the version 1 baseline.json object) and files
(a map from the names below to UTF-8 text). File names in the recipe
are project-relative SDK destinations. The server only writes fixed names
inside a temporary directory and deletes it at the end of the request.
No graph project, worker activation or topology is required.

| Operation | Inputs | Artifact |
| --- | --- | --- |
| enrich | features.json, measurements.json | enriched_features.json |
| train | enriched_features.json | model.json |
| evaluate | enriched_features.json, model.json, threshold | evaluation.json |
| export | model.json, threshold, units_per_cost (default 10) | metric.toml |
| inspect | enriched_features.json, model.json, evaluation.json | none |

Numeric options are top-level fields. The response contains report and
artifact (text or null). Training returns stage reports and model coefficients.
Inspection accepts min_abs_error, direction (both, below_expected or
above_expected) and limit. It verifies evaluation hashes before returning
ranked records. The optional Jupyter inspector queries Features on demand.

Use the v2 E08 notebook from examples_v2/notebooks. Run all steps in order
after editing inputs. Each step uploads its input files again. Keep the
original cache and measurements in the project. The exported TOML is a
planning metric and the [model JSON](baseline.json.md) extends SDK 1.x with quantity metadata.

HTTP expressions support tx, rx, measures and features, arithmetic (+ - * /),
math.log10, abs, min, max, eq, ne, lt, le, gt and ge. Arbitrary Python
expressions are not supported. The API is intended for a trusted internal
Network deployment. It does not provide user authentication or job queues.


Use the [common measurement format](features.json.md). Each stage selects its
target with `fit.y_expr` (default `measures.rssi`). Set filters and expressions
for the chosen quantity. Missing targets are skipped and a stage with no usable
target fails. For packet loss use `"y_expr": "measures.loss_rate"` and add
`"quantity": {"unit": "%", "better": "lower"}` at the recipe root.

The direction defaults to higher. The unit defaults to dBm for RSSI and is
otherwise blank. The threshold is inclusive. A prediction at the threshold
costs 2. Each units_per_cost of deterioration increases cost by 1, with a
minimum cost of 1. Legacy RSSI keyword arguments remain supported.
