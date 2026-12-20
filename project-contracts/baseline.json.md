# SDK v2 calibration recipe and trained model

The [E08 recipe](../examples_v2/projects/v2_e08_baseline_copel/baseline.json)
is a version 1 JSON object. All five file paths are required, distinct and
relative to the project folder. See the [API](calibration.md) for operations.

| Field | Meaning |
| --- | --- |
| `version` | Required recipe version. Use `1`. |
| `data` | Required path to the raw `features.json` input. |
| `enriched` | Required path for the enriched cache, typically `enriched_features.json` in the project. |
| `measurements` | Required [measurements](features.json.md) file. |
| `model` | Required destination path for the fitted model JSON. |
| `metric` | Required destination path for the exported metric TOML. |
| `filters` | Optional filters applied to the enriched training records before fitting. |
| `stages` | Fit stages with a name, optional additional filters, and a `fit` configuration. See the example for fixed terms, learned terms and their constraints, and the response expression. |

Optional quantity metadata applies to the final target. Training requires
1–32 named stages. Each fit defines fixed_terms and learned_terms as maps
of names to expressions. The target fit.y_expr defaults to measures.rssi.
Fixed coefficients and learned priors can reference earlier learned
coefficients as stage.term. The last stage produces the saved model.
Evaluation does not require training stages.

## Training quantile and diagnostic impact

Each stage accepts an optional numeric `stages[].fit.tau` strictly between
0 and 1. The default is 0.5 (median). For RSSI, 0.25 targets a lower,
more pessimistic quantile and 0.75 targets a higher, more optimistic one.
For quantities where lower is better, the interpretation reverses.
Earlier fits can influence later stages through fixed coefficients or priors.
Changing `tau` requires retraining. The evaluation threshold stays independent.

For example, with a threshold of −80 dBm and a measurement of −82 dBm,
a prediction of −78 dBm yields **Investigate**, while −81 dBm yields
**Review design**. An optimistic fit can increase investigation flags.
A pessimistic fit can make a borderline installation fault look like a
design limitation. These labels guide inspection and cannot establish cause.

## Model handoff

Network writes y_expr, fixed_terms, fixed_coeffs, learned_terms,
learned_coeffs, intercept, training_info and quantity. Example fragment:

    {
      "y_expr": "measures.loss_rate",
      "quantity": {"target": "measures.loss_rate", "unit": "%", "better": "lower"}
    }

The target must equal y_expr. The unit is a string without implicit
conversion. Allowed directions are higher and lower. Evaluation and export
use saved metadata. Conflicting recipe values fail validation. Threshold
and cost scale belong to the consuming study. Training and evaluation
also generate training_result.json and evaluation.json. Regenerate reports
after training because adding metadata changes the model hash.

For legacy models without quantity, supply metadata in the consuming recipe.
Defaults are higher and an empty unit, except RSSI defaults to dBm.
Explicitly set lower for an older loss model. SDK 1.x uses workspace-relative
paths and requires RSSI. See the [legacy example](../examples/projects/e08_baseline_copel/baseline.json).
