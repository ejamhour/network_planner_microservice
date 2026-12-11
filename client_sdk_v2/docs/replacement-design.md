# AI-assisted redesign of an existing network

The authoritative format is the [SQL replacement contract](../../project-contracts/replacement-sets.md).
This guide explains how an agent can turn engineering objectives into a reviewable
recipe. An agent authors SQL and profiles; SQLite performs selection, the SDK
prepares files, and the normal planning service validates and solves the new study.
The method is technology-independent and is not limited to LTE-to-secondary-radio
migration. It also supports mesh equipment upgrades and directional/B2B designs.

## Work from evidence, not invented instance attributes

Read the resolved source with `read_existing_network`. Inspect its actual tables,
profile catalogs, IDs, interface ownership, saved topology and available evidence.
`network.tables()` returns defensive copies; `preview['schema']` exposes SQL columns.
Use the contract's canonical names. There is no `instances` SQL table, computed
`rank_lte` field, implicit equipment rank or implicit `bad` classification.

Establish these design choices from the user's objective and available inputs:

- Original equipment scope: technology, profile and/or explicit IDs.
- Selection evidence: calculated rank, preferred-link metric, relationships,
  proximity or inventory attributes, with explicit numerical thresholds.
- Replacement hardware: full device profiles, interfaces, antennas, height,
  route/relay flags, frequencies, transmit powers and metric assumptions.
- Derived topology rules: eligible endpoints, distance limits and degree.
- Success criteria: connectivity plus acceptable link/path quality. A successful
  solver response does not mean every device is served or its link budget is good.

Unknown evidence stays unknown. For imported networks without ranks, select by
IDs, profiles, topology or supplied metrics; do not fabricate a prior solve.
Do not silently translate null rank into unreachable. The canonical unreachable
pattern requires calculation provenance and an enabled original interface.

## Compose a recipe

1. Define reusable views for recurring joins. Views may expose several columns;
   they cannot take bound parameters. Keep business thresholds visible in SQL.
2. Define ordered sets, each returning one `device_id` column. Use AND to intersect,
   UNION to combine alternatives and `IN (...)` for exact equipment restrictions.
3. Add ordered `{from_set, replace_with}` actions. First assignment wins and all
   queries see original evidence. A view referencing a set can only be used after
   that set has been evaluated. Avoid circular dependencies.
4. Define target profiles and resulting connectivity/metrics explicitly. Selecting
   an equipment replacement does not generate its RF links or choose its parent.

### One equipment instance or a known list

```sql
SELECT device_id FROM devices
WHERE device_id IN ('asset-12', 'asset-27')
```

Returned IDs are validated; an SQL filter containing an absent literal simply
selects no row. Compare selected membership with the intended list in the preview.

### Poor preferred link on a chosen technology

```sql
SELECT DISTINCT device_id FROM preferred_links
WHERE tech = 'lte' AND metric > 3.5
```

This uses the preferred edge cost, not accumulated rank or alternative-parent
metrics. Replace `'lte'` and the threshold with the study's explicit choices.

### Parent equipment serving a poor preferred child link

```sql
SELECT DISTINCT parent_device_id AS device_id
FROM preferred_links
WHERE tech = 'ge_orbit' AND metric > 3.5
  AND parent_device_id IS NOT NULL
```

The action replaces parent **equipment**, not an edge. The target profile might
have directional antennas or multiple same-technology interfaces. This recipe
does not aim antennas, impose a particular child-parent link, or remove secondary
parents by itself; define the resulting equipment/topology and use the appropriate
planning workflow. A B2B arrangement may be modeled as a dedicated equipment profile.

### Good original routes, restricted by source profile

```sql
SELECT DISTINCT e.device_id FROM equipment e
JOIN equipment_rank r ON r.device_id = e.device_id
WHERE e.device_profile = 'field_router'
  AND r.tech = 'ge_orbit' AND r.rank < 2.0
```

An equipment instance can have several radio ranks. This query means at least one
matching interface; it does not claim the device has a unique aggregate rank.
Use a view to expose the interface columns if the distinction matters to review.

### Devices near an earlier group

```sql
SELECT DISTINCT source.device_id FROM equipment source
JOIN needs_upgrade target ON source.device_id <> target.device_id
JOIN equipment location ON location.device_id = target.device_id
WHERE source.device_profile = 'field_router'
  AND distance_m(source.lat,source.lon,location.lat,location.lon) <= 10000
```

Here `needs_upgrade` is an earlier set of original equipment records. The match
is geometric. Compare the selected radius to the candidate topology limit, then
calculate RF quality. No automatic repeater placement or nearest-N gateway
allocation is implied. If no qualifying nearby equipment exists, report the gap
instead of changing thresholds silently.

## Preview before changing the derived study

```python
from cisei_planning_sdk_v2.authoring import read_existing_network, preview_replacements
from cisei_planning_sdk_v2.jupyter import show_replacement_preview

original = read_existing_network(source_folder)
preview = preview_replacements(original, recipe=recipe_path)
show_replacement_preview(preview)
```

The display contains collapsed SQL/view definitions, selected equipment and
ordered action counts. Check zero selections, overlaps, no-op assignments,
unknown evidence, duplicate coordinates and whether intended devices are excluded.
Selections from several actions are not independent counts: earlier actions
consume equipment. Never use names or UI labels as proof of a changed internal
technology; check profile/interface/metric/connectivity keys consistently.

## Prepare and evaluate the new network

```python
from cisei_planning_sdk_v2.authoring import prepare_replacement_project

report = prepare_replacement_project(
    original, destination_folder, recipe=recipe_path,
)
```

Use a separate destination. For intentionally replacing a prepared destination,
`reapply=True` backs up previous inputs and generated outputs. Do not add it to
an agent's default retry: inspect the existing state and intended change first.
The original snapshot is the source for reruns. The report archives selection
evidence; the output scenario contains resolved equipment and normal planning
inputs, not the SQL recipe sections.

Next open/sync, validate, build, activate, generate candidates, compute metrics,
and solve the derived network. Reuse verified raw feature caches through SDK
restore mechanisms, not by transplanting old solution ranks or costs. Check
unserved devices, isolated candidates, high-cost links, multi-parent behavior
and model assumptions. Forwarding through an existing routing-capable field
device does not add a new pole/repeater site.

The [cell-based example 3](../../examples_v2/notebooks/v2_example_3_lte_hybrid.ipynb)
and [panel version](../../examples_v2/notebooks/v2_example_3_lte_hybrid_panel.ipynb)
share their original and derived projects. The panel specialization is in
`jupyter.panels.hybrid`; it orchestrates the same SDK methods. SQL recipe
preparation is an SDK capability, not an MCP endpoint or an AI-only feature.
