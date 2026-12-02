# SDK v2 examples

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

[Example 3 — LTE / Wi-SUN hybrid](notebooks/v2_example_3_lte_hybrid.ipynb)
is the cell-based two-phase study using `LTE_hybrid_phase1` and
`LTE_hybrid_phase2`. Solve LTE, close phase 1, prepare equipment replacements,
then rebuild and solve the complete hybrid Graph. Phase 2 begins recipe-only;
prepare it once. Matching phase 1 raw features can be transferred without its
solution/topology. There is no panel version yet.

Start with [E06 mesh replanning](notebooks/v2_e06_mesh_replanning.ipynb).
Its [prepared project](projects/v2_e06_mesh_replanning/README.md) includes a
saved mesh solution and feature cache. You can inspect the network and try
a different connection for one radio.

Prepare the workspace and SDK in the terminal, then select that Python
environment as your notebook kernel. The notebook reports the installed SDK
version. SDK v2 example distribution through the existing API is pending.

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
