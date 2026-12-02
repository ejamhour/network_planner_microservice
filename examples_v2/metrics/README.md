# Metrics

Workspace folder for dependencies of migrated examples. The initial v2_e06
project is self-contained: its local scenario embeds antenna profiles and the
calibrated metric. No unrelated datasets are copied into this folder.

The hybrid phase 2 project keeps its editable LTE and Wi-SUN formulas in its own
`metrics/` folder. Its `scenario.toml` and preparation recipe declare them with
`[files.metrics]`. Paths are relative to the project/recipe folder and must stay
inside it. The SDK synchronizes these files as inputs; the server validates and
embeds their contents only in the compiled scenario. Editing a metric file
requires syncing and rebuilding before regenerating candidates/metrics/results.
