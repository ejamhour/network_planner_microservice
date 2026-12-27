# Existing-network equipment replacement — manual and SQL recipes

Status: implemented in SDK v2; reviewed against source on 2026-12-08.
This contract supersedes the provisional predicate-based `compile_replacements`
design. That method and `authoring/replacement_sets.py` no longer exist.
Ordered equipment replacement actions select devices by ID or by SQL set. Legacy CSV `replacement.rules` still
has a compatibility implementation; it is not this contract.

## Purpose and ownership

Replace selected **equipment instances** in an existing network to prepare a
new technology-design study. A target device profile specifies its interfaces,
antennas, routing capabilities and hardware defaults. It may represent a single
radio, dual technology, directional or composite/B2B equipment. This is local SDK
input authoring, not a server replacement endpoint or a solver operation.

The existing network can originate from CISEI planning or an external inventory
and topology adapted to the canonical records below. A previous CISEI solve is
not mandatory. Selecting by calculated evidence requires that evidence to exist.
The original network is frozen before selection. Replacements never cascade.
Normal server validation, compilation, candidate generation, metric calculation
and solving establish the resulting network afterward.

Implementation: `client_sdk_v2/src/cisei_planning_sdk_v2/authoring/`
`existing_network.py`, `network_selection.py`, `replacement_projects.py`.

## SDK entry points

Import these functions from `cisei_planning_sdk_v2.authoring`:

| Function | Behavior |
| --- | --- |
| `read_existing_network(source, *, result=None)` | Read and validate an immutable defensive snapshot; no planning or writes. |
| `read_replacement_recipe(path)` | Parse the recipe; deeper SQL/profile checks occur in preview/preparation. |
| `select_network_groups(source, sets, *, views=None, replacements=(), profiles=None, result=None, max_query_steps=10_000_000)` | Pure in-memory SQLite selection and assignment preview. |
| `preview_replacements(source, *, recipe, result=None, max_query_steps=10_000_000)` | Read recipe, merge target profile definitions for selection validation and return preview; no writes. |
| `prepare_replacement_project(source, destination, *, recipe, result=None, equipment_evidence=None, overwrite=False, reapply=False)` | Validate, select and publish a derived project locally. `equipment_evidence` must remain `None`; canonical tables provide evidence. |
| `prepare_derived_project(source, destination, *, recipe, result=None, reapply=False, equipment_evidence=None)` | Existing public dispatcher; SQL recipes use the same preparation path. |

A source can be an `ExistingNetwork`, resolved scenario dictionary, `{scenario,
result}` bundle, JSON snapshot path, project folder or project handle with `.path`.
Folders prefer `compiled_scenario.json`, otherwise `scenario.toml` must have
embedded `sites`. CSV-only sources must be compiled first by the normal service.
The reader does not reconstruct instances from CSV. Optional result evidence
comes from the explicit argument (dictionary or JSON path), bundle or local
`result.json`. Files/folders must not follow symlinks. IDs, ownership, topology
references, finite nonnegative saved ranks/metrics and available input identity
metadata are checked. External networks must be mapped into this vocabulary;
there is no automatic importer for arbitrary external schemas.

## Canonical entities, mandatory fields and optional evidence

`compiled_scenario.json` is resolved configuration, not a solved network.
Top-level `devices`/`interfaces` are **profile catalogs**; instances are inside
`sites[].devices[]` and `sites[].interfaces[]`. Do not query profile catalogs as
if they were field equipment. A site can own multiple equipment instances and
an instance can own multiple interfaces. IDs need not follow a generated pattern.

| Entity | Mandatory snapshot identity | Optional evidence/attributes |
| --- | --- | --- |
| Site | Unique nonempty `site_id`; `devices` and `interfaces` arrays | `lat`, `lon`, `x`, `y`, kind, descriptive attributes |
| Equipment | Unique nonempty `device_id`; ownership by its containing site | `device_profile`, initial `rank`, connected/routing flags, mounting height, custom attributes |
| Interface | Unique nonempty `interface_id`; `device_id` belonging to the same site | Interface profile, technology, enabled/relay flags, radio parameters |
| Saved node | `node_id` referencing an existing interface; unique within its record list | `rank`, `parent`, alternate parents, ownership metadata |
| Saved edge | Distinct `src`, `dst` referencing existing interfaces | Finite nonnegative `metric`, technology and descriptive data |

Profile provenance is not mandatory for pure ID-based selection. Preparation
requires known target profiles with valid radio/antenna references and complete
hardware defaults. Existing definitions cannot be silently changed: use a new
profile ID if the configuration differs.

Missing optional data affects only conditions that use it. SQL NULL follows
SQLite semantics (`NULL > 3.5` does not match; use `IS NULL` explicitly).
Missing rank must not globally exclude an instance from ID/profile selections.
Initial `devices.rank` differs from calculated `planned_nodes.rank`. Calculated
ranks belong to interface records; there is no implicit device-level aggregation.
`planned_nodes.parent` identifies the preferred parent interface. Secondary and
candidate links must not be substituted for the preferred-link metric.

Unreachable versus unknown: JSON null/absent calculated rank alone is not proof
of unreachable service. `:has_calculated_solution` is true only when the result
has nonempty `project_run` and `topology_origin != 'installed'`. The current
unreachable recipe joins enabled `interfaces` to `rpl_nodes`, left joins
`planned_nodes`, and checks this provenance plus `n.rank IS NULL`. It includes
interfaces omitted from the solved reachable set. Imported unknown evidence
without this provenance remains unknown. This is a provenance check, not an
independent proof that every external result is complete.

## SQL tables and standard views

SQLite runs in memory over copied original records. No persistent database is
created. Tables are `sites`, `devices` (instances with `site_id`), `interfaces`,
`rpl_nodes`, `interface_inventory`, `planned_nodes`, `planned_edges`,
`metric_edges`, and `candidate_edges`. The latter contains declared
`scenario.net.candidate_edges`, not automatically all generated result candidates.
Known optional columns exist even for empty tables. Additional actual attributes
become columns; structured attributes are JSON text accessible with `json_extract`.
`preview['schema']` is the runtime inventory of columns, not a profile schema.

| Standard view | Columns and cardinality |
| --- | --- |
| `equipment` | All device columns plus site `lat`, `lon`; retains equipment with missing coordinates. |
| `equipment_rank` | `device_id`, `site_id`, `interface_id`, `tech`, calculated `rank`, `parent_interface_id`; one row per interface present in `planned_nodes`. |
| `preferred_links` | Child `device_id`, `site_id`, `interface_id`, `tech`, `parent_interface_id`, `parent_device_id`, `metric`; joins the preferred parent to its edge in either stored orientation. Missing metric remains NULL. |

Use `DISTINCT device_id` where several interfaces/edge rows can match.
Technology is an explicit filter, not built into the views. `equipment_rank`
does not collapse multiple interface ranks into an invented equipment rank.

## Recipe syntax and evaluation

A recipe file is local TOML, conventionally `extension.toml`; the filename is
not mandatory. It contains required nonempty `[sets.<name>]`, optional
`[views.<name>]` and ordered `[[replacement]]` actions. Each set/view accepts
exactly `select = "SQL"`. Names are case-insensitively unique simple identifiers
starting with a letter; they cannot shadow source tables, standard views,
other sets/views or `sqlite_` names.

Views may expose multiple columns. They are ordinary SQLite views, not stored
procedures, and cannot contain bound parameters. They are registered before set
evaluation; a named set referenced through a view must already be materialized
when that view is used. View-to-view dependencies are resolved by SQLite;
unknown/circular definitions are errors, including in unused views.

Sets run in TOML declaration order. Each query must return **exactly one column
named `device_id`**, containing existing equipment IDs. Duplicates collapse;
membership is reported in original equipment inventory order. Each evaluated
set becomes a table of its selected **original device records**, not arbitrary
columns from its SELECT. Later sets can reference earlier groups. Forward/self
set dependencies are rejected when unresolved. To reuse coordinates or calculated
evidence, join the group to `equipment` or the appropriate evidence view.

SELECT predicates express intersections (AND), UNION expresses alternatives
(OR), and `WHERE device_id IN (...)` restricts to individual instances. All groups
see the same original network, including equipment selected in other groups.
A group does not consume equipment and does not itself assign a replacement.

Each `[[replacement]]` specifies exactly one of `device_id` and `from_set`,
plus `replace_with` and an optional `link_assignment` table. Manual recipes
require no SQL. Both selectors operate on the original network. The first
matching rule wins, including an unchanged profile. Target names resolve to
device profiles or assemblies in disjoint namespaces.

### Multiple radios at one site

```toml
[assemblies.bridge]
devices = ["ge_radio_1", "ge_radio_2"]

[[assemblies.bridge.internal_links]]
src = "d0:i0"
dst = "d1:i0"
metric = 0.0

[[replacement]]
device_id = "AGU-S-GE-014:d0"
replace_with = "bridge"

[replacement.link_assignment]
"d0:i0" = ["AGU-S-GE-011", "AGU-S-GE-058"]
"d1:i0" = ["AGU-S-GE-015"]
```

The first member retains the original device ID. Additional members receive
unused IDs on the same site. Each profile defines connectivity and routing.
The original mounting height is inherited when a member profile omits it.
Local aliases index members and their profile interfaces from zero. The
preview and report return the actual device IDs and interface mapping.
Declare internal links only for wired pairs. Independent POP radios use
connected profiles and need no internal link.

For an assembly or explicitly mapped profile, assign every incident RF link
exactly once by original peer site ID or original peer interface ID. Use
interface IDs for ambiguous sites. Both ends may be replaced in one recipe.
Each selected device uses the same mapping for that action. Missing, extra,
ambiguous and incompatible assignments fail before publication. Existing
internal links must retain valid endpoints. Ordinary profile replacements
without a mapping retain their previous behavior.

Recipe additions may use existing scenario/catalog sections (`scenario`,
`antennas`, `antenna_library`, `interfaces`, `devices`, `metrics`, `net`) and
`[files.metrics]`. This path permits only `connectivity` inside `net`, not recipe
fixed-topology imports. Inline/file metrics for the same recipe technology
conflict. Metric paths must be safe project-relative files beside the recipe.

### Query limits and functions

Only single read-only SELECT/WITH statements and allowlisted functions run;
no writes, ATTACH, PRAGMA, schema inspection or extension loading. Query length
is at most 100,000 characters, with a default 10,000,000-step execution budget
for each set (checked every 1,000 VM steps). Errors raise `ReplacementSetError`.
Views execute within the consuming set's restrictions. Views are validated for
resolution even if unused; they are not materialized or evaluated as full scans
just to preview their column schema.

Allowed functions: `distance_m`, `coalesce`, `ifnull`, `nullif`, `abs`, `round`,
`lower`, `upper`, `length`, `trim`, `ltrim`, `rtrim`, `substr`, `substring`,
`instr`, `replace`, `like`, `glob`, `json_extract`, `json_type`, `json_valid`,
`json_array_length`. Engine availability still applies. Do not assume arbitrary
SQLite functions, aggregates or stored procedures are exposed.

Queries for sets bind `:infinity` and `:has_calculated_solution`. Views cannot
use those bound parameters: keep such predicates in a set query.
`distance_m(lat1,lon1,lat2,lon2)` is inclusive when used with `<= radius`, in
metres, great-circle distance with Earth radius 6,371,008.8 m; invalid/missing
WGS84 coordinates return NULL. Proximity proves neither RF feasibility nor
capacity. There is no special counting/nearest-N parent-assignment mechanism;
that engineering problem belongs to candidate-link selection, not replacements.

## Small example

This example assumes `lte_leaf` source equipment and a target profile
`other_radio_router` already defined in the source or recipe catalogs.

```toml
[sets.needs_new_tech]
select = """
SELECT DISTINCT device_id FROM preferred_links
WHERE tech = 'lte' AND metric > 3.5
"""

[views.strong_lte]
select = """
SELECT DISTINCT e.* FROM equipment e
JOIN equipment_rank r ON r.device_id = e.device_id
WHERE e.device_profile = 'lte_leaf' AND r.tech = 'lte' AND r.rank < 2.0
"""

[views.target_locations]
select = """
SELECT e.* FROM equipment e
JOIN needs_new_tech t ON t.device_id = e.device_id
"""

[sets.gateway_candidates]
select = """
SELECT DISTINCT source.device_id FROM strong_lte source
JOIN target_locations target ON target.device_id <> source.device_id
WHERE distance_m(source.lat,source.lon,target.lat,target.lon) <= 10000
"""

[[replacement]]
from_set = "needs_new_tech"
replace_with = "other_radio_router"

[[replacement]]
from_set = "gateway_candidates"
replace_with = "lte_other_gateway"
```

The second target profile must also be defined. There is no fixed LTE requirement
in the engine: profile, technology and thresholds are recipe choices. See the
[working recipe](../examples_v2/projects/LTE_hybrid_phase2/extension_sql.toml)
for full profile/metric/connectivity additions and calculated-unreachable handling.
Its GE Orbit naming and numerical parameters are demonstration assumptions.

## Preview, preparation and persistence

```python
from cisei_planning_sdk_v2.authoring import (
    read_existing_network, preview_replacements, prepare_replacement_project,
)

network = read_existing_network(source_folder)
preview = preview_replacements(network, recipe=recipe_path)
# Optional Jupyter display: show_replacement_preview(preview)
report = prepare_replacement_project(network, destination_folder, recipe=recipe_path)
```

Preview format is `cisei-network-selection-preview`, version 1. It contains
`sets` (ordered ID memberships), `groups` (SQL, count, device IDs and copied
records), `views` (definitions), `schema`, `parameters.has_calculated_solution`,
`assignments` (`id`, `original`, `replace_with`, `replacement_index`) and
`diagnostics` (set membership plus per-action selected/excluded IDs). No-op and
already assigned exclusions have explicit reasons. Empty valid sets are allowed.
SQL syntax/reference errors, unknown returned IDs and invalid target profiles
fail before publishing. Preview is not full server validation or RF assessment.

Preparation preserves equipment/site identities, coordinates and descriptive
metadata. Changed hardware and interface defaults come from the target profile;
old instance height/orientation overrides are not blindly retained. Existing
interface IDs are reused when their interface profile remains; new interfaces
receive collision-free IDs. Unrelated equipment stays intact. Compatible explicit
and saved selected links may remain as **candidate offers**, not fixed routes.
Obsolete/incompatible endpoints are reported in `affected_links`; old calculated
RF costs do not become new solve results. No assumption of one radio per site.

The destination receives ordinary embedded `scenario.toml`, a copy of the recipe
as `extension.toml`, referenced assets, `source_network.json` (original canonical
scenario/result evidence) and `replacement_report.json`. Views, sets and actions
are removed from the derived server scenario. Source files are unchanged. No
new `compiled_scenario.json` or `result.json` is fabricated by preparation.
The report format is `cisei-replacement-set-project`, version 1, and includes
source/recipe SHA-256, `selection_preview`, `sets`, `assignments`, diagnostics,
`changed_count`, per-device `replacements`, and `affected_links`.

Source/destination folders must be separate and non-nested. A standalone source
snapshot must not reside inside the destination. New/recipe-only destinations
are supported. Existing prepared projects require explicit
`overwrite=True` (or the compatibility alias `reapply=True`) even for identical
inputs. The SDK stages new inputs, backs up previous inputs and generated
outputs under `.outputs/replacement-backups/`, and publishes with rollback on
publication failure. The report then includes `previous_project_backup`.
Reruns must use the original network, never feed the replaced destination back
as the source unless a distinct new redesign is explicitly intended.

After preparation, explicitly open/sync, validate, build, activate, build
candidates, compute technology-specific metrics and solve through the normal SDK.
Reusing raw feature caches is separate from copying old ranks or solved routes.

## AI-assisted technology design

An AI agent can author the recipe from engineering objectives, but should expose
the views/sets and preview counts for review before changed project preparation.
Use the [authoring guide](../client_sdk_v2/docs/replacement-design.md) for common
query patterns, evidence checks, and the complete design sequence.
The SQL engine replaces bespoke predicate scripts; it does not decide business
thresholds, invent missing measurements or guarantee service/capacity.
