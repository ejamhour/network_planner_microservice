# SDK v2 examples

[Example 1 — LTE planning](notebooks/v2_example_1_lte_planning.ipynb) starts
from site and sector inputs, builds and solves an LTE plan, and lets you
inspect candidate and selected links through the Features service.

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
