# SDK v2 examples

## Shared service context

Call `configure_context` once before opening a project or creating a panel.
The SDK reads Network from `NETWORK_SERVICE_URL` and Features from
`PLANNING_FEATURES_BASE_URL` or `FEATURES_SERVICE_URL`. To override either
address, set `network_url` or `features_url` in that opening call.

```python
from cisei_planning_sdk_v2 import configure_context

context = configure_context(network_timeout=1900.0, features_timeout=300.0, debug=False)
```

Choose timeouts for the study. Planning calls and panels inherit the client
context, so omit `geo_base_url` and `geo_timeout`. In E08 and E09 call `inspect_divergent_links` without a Features client.
Planning SDK v2 opens a worker on first inspection and reuses it until
`inspector.close()` or **Liberar sessão**. A caller-supplied client stays caller-owned.
Existing clients retain their settings. Reopen the project after changing the context.

## Notebooks

[E13.01 — AGU-S diagnosis and review](notebooks/v2_e13_01_diagnostico_agu.ipynb) uses the original installed network. Confirm an engineering decision in step 8 to save it.

[Example 1 — LTE planning](notebooks/v2_example_1_lte_planning.ipynb) starts
from site and sector inputs, builds and solves an LTE plan, and lets you
inspect candidate and selected links through the Features service.

[Example 1 — LTE planning panel](notebooks/v2_example_1_lte_planning_panel.ipynb)
is an experimental version with a normal project-opening cell, action buttons and
revisitable output tabs. It keeps collapsed command help and opens the same
LTE project as the original notebook, sharing its identity, inputs, cache and results.
Run planning from one notebook at a time.
Run the opening cell, then the panel cell. It requires working
ipywidgets rendering in the selected Jupyter kernel.

[Example 2 — LTE 450 simulation](notebooks/v2_example_2_lte_simulation.ipynb)
is the exposed-cell SDK 2.0 migration of the 86-client, five-tower COPEL study.
It preserves the fixed sectors and custom bidirectional link-margin metric,
with collapsed argument explanations and automatic metric batches. The [panel version](notebooks/v2_example_2_lte_simulation_panel.ipynb) opens
the same v2 project and restores calculated features/results without recomputation.

[Example 3 — LTE / GE Orbit hybrid](notebooks/v2_example_3_lte_hybrid.ipynb)
uses two solved projects, `LTE_hybrid_phase1` and `LTE_hybrid_phase2`, and SQL
replacement sets. Its `_panel` version uses the same projects.

[Example 4 — Mesh tutorial](notebooks/v2_example_4_mesh_tutorial.ipynb) demonstrates
direct links, followed by repeater construction. It is intentionally cell-based.

[E06-01 — Complete AGU-S study](notebooks/v2_e06_01_agu_projeto_completo.ipynb)
and its `_panel` version cover construction, inspection/replanning, final solve,
pruning and load-weighted path evaluation using `v2_e06_agu_redesign`.

## Installation and demonstrations

Download `/examples/prepare_workspace.py` from Networking and run it in the
terminal. It installs SDK v2 `[jupyter]` and the Features notebook SDK, then
retrieves this collection from `/examples/v2/manifest.json`. Select that Python
environment as the notebook kernel. The default Features endpoint inside Docker
is `http://features:8080`; use the preparation script's endpoint options for
notebooks outside the Docker network. Installed notebook paths are relocated
to the selected workspace.

Each distinct study includes its solved project, scalar link metrics, saved
Features, and `restore-inventory.json`. No private session credential or delivery
database is distributed. Opening a fresh copy restores the supplied checkpoint;
it does not extract Features or solve. For a demonstration, open the project and
load saved network/evaluation views. Do not execute construction or metric cells
unless intentionally changing the study. Panel readiness reflects the actual
server state. Existing workspace files are preserved during installation.

Notebook actions show a short message when something fails. For troubleshooting,
start the notebook kernel with `CISEI_NOTEBOOK_DEBUG=1` to see exception details.

Use E06 as a reference when writing other examples. Explain the practical goal,
what the reader should see, and which decisions they need to make. Keep code
cells to the necessary calls. Put error handling in the SDK's Jupyter
integration and show plain-language messages by default. Let each planner's
workflow determine the notebook's steps. Follow the
[SDK notebook requirements](../docs/internal/engineering/sdk-ui-contract.md#user-facing-notebook-requirements).

Use task-based names for notebook and project files. Keep the `v2_` prefix and
example ID so readers can match each notebook to its project.

## Model for new examples

Use a normal cell to open the existing project, then a small cell to construct
and display its planning panel. A notebook variant changes presentation, not
project identity or storage. Keep the remaining actions in the panel, with
revisitable output tabs and collapsed command/argument help. Put callbacks,
readiness handling and error handling in the SDK.

Each panel shows a run summary: the last successful action, its submitted
arguments and UTC timestamp, and whether displayed results are current, partial
or outdated. Saved results are labeled as retrieved; do not imply that current
settings were used to compute them. Changing settings never starts work. Rebuild
the panel's own viewers after an action and mark dependent outputs outdated.
Widgets require a live kernel; previously displayed results in another notebook
do not refresh automatically. This model applies to future examples; existing
examples are retained until explicitly migrated.
