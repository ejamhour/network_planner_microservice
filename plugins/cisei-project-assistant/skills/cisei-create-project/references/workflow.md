# From inventory to a project

## Establish inputs and criteria

Inspect the supplied inventory, source project and deployment settings. Resolve
the required essentials: actual root/access sites; routing and interface roles;
coordinates/CRS; hardware, frequencies, powers, heights, antennas; allowed link
roles/distances and degree; metric/feature dependencies; service-quality and
redundancy targets. Ask only for missing decisions that affect the design.
If asked for an initial draft, list assumed values alongside the draft.

Copy the relevant template into the user's workspace and replace its fictional
rows and assumed equipment. Do not change real site IDs to match a template.
Validate CSV widths, unique IDs, complete coordinate pairs and profile references.
Keep generated cache/result files out of `[files]`.

## Ordinary SDK v2 execution

The host must provide Python/SDK and service access. This sketch assumes a new
project with existing reviewed inputs; URLs and paths must be configured for
that host. Check each returned report before the next call:

```python
from cisei_planning_sdk_v2 import PlanningClient

client = PlanningClient(network_url, workspace=workspace_path, timeout=600)
project = client.open_project(project_path, mode="new")
synced = project.sync()
validation = project.validate()
# If validation["valid"] is false, fix its issues and sync again before build.
build = project.build()
# Continue only after a valid build.
active = project.activate()
```

For an existing server project use explicit `mode="resume"`; do not create a
new identity merely because the notebook kernel restarted. `ProjectChoiceRequired`
means the caller must choose new/resume deliberately. To continue after an
explicit close, create new server storage, sync, restore delivered artifacts
and activate. `project.status()` distinguishes readiness stages.

Cell sequence:

```python
candidates = project.cell.build_candidate_edges(
    primary_tech="lte", sector_aware=True, limit_m=2000, degree=3,
)
# Optional only when the project permits it:
preview = project.cell.tune_sectors(apply_rotation=False)
# Apply explicitly if appropriate; then inspect rebuilt candidates.
metrics = project.cell.compute_metrics(
    geo_base_url=features_url, feature_group="terrain_propagation",
)
# Solve only when metrics["valid"] and metrics["complete"].
solution = project.cell.solve(parent_set_size=2)
```

These illustrative distance/degree values are template assumptions. For Graph,
rules live in `[[net.connectivity]]`; use
`project.graph.build_candidate_edges(preserve_existing=False)` followed by its
own metric/solve methods. For Mesh repeater placement, use documented
`project.mesh.add_repeaters(...)` before Mesh candidate generation, then metrics
and solve; consult Mesh contracts for pole inputs and preparation controls.
Do not route an existing-site Wi-SUN study through repeater placement.

The core metric method computes one batch, or all candidates if no size is
specified. In notebooks use `compute_cell_metrics` / `compute_graph_metrics`
to advance batches and save them. For ordinary Python scripts explicitly follow
`batch.next_offset`. Stop on an invalid report and inspect its issues. See the
packaged SDK Features guide for all parameters and recovery details.

## Derived hybrid study

1. Plan and solve the LTE-only project. Its saved `result.json` provides ranks
   for selecting equipment; it is not an installed topology instruction.
2. Close phase 1 only after delivery is complete. Prepare phase 2 with
   `prepare_derived_project(source_path, destination_path, recipe=recipe_path)`
   from `cisei_planning_sdk_v2.authoring`.
3. Review ordered replacement rules and affected-device counts. Predicates
   match original rows, first match wins. Rank comparisons and unreachable
   matching are distinct; a final profile-only rule is an unconditional fallback.
   Optional nearest-N selection further limits eligible gateways by terminal
   demand. Follow the current replacement contract for exact fields.
4. Open phase 2 as a distinct project, sync and validate. To reuse raw values,
   call `phase2.restore_features_from(source_path)` while the destination has
   fresh synced storage; then build and activate. Own saved phase-2 restoration
   takes precedence when reopening an existing study.
5. Rebuild the complete Graph, compute metrics and solve. Replacement gateways
   remain floating; LTE parents can change. There is no copied root rank or
   fixed-link preservation in this simplified workflow.

Identical derived inputs can be reused by the current helper. A changed prepared
study needs deliberate `reapply=True` or a new destination. Reapply preserves a
backup but changes inputs and invalidates generated state; do not request it
solely because a notebook display is stale. Preserve successful studies.

## Review and deliver

Report authored versus validated versus calculated state, missing/unreachable
sites, metric and feature selection, parent alternatives and unresolved
engineering assumptions. Evaluate the user's acceptance criteria separately
from a low routing score. Save/retain the inputs and delivered outputs; describe
where each is stored. `get_metrics()` and saved result inspection do not need
new Features work. Close only when ending the project, with an explanation of
its server-storage deletion semantics.
