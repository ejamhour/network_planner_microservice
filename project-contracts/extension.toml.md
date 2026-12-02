# Project equipment replacement recipe (SDK v2)

Replacement is optional **local input authoring**, not server planning. Import
`prepare_derived_project` from `cisei_planning_sdk_v2.authoring`. It reads a source
project's `scenario.toml`, `[files].nodes` CSV, an `extension.toml` recipe and,
when rank predicates are used, its saved result. It writes a separate derived
input bundle; the source remains unchanged. No server request is made.

## Preparation flow

```python
from cisei_planning_sdk_v2.authoring import prepare_derived_project

report = prepare_derived_project(
    source_project.path,
    workspace / "projects/v2_example_3_lte_hybrid",
    recipe=recipe_path,
)
```

`source` accepts a directory or SDK Project handle. `destination` must be new,
empty, or contain only the exact recipe at `extension.toml`. Existing studies
are never overwritten: use a new destination for a changed recipe. `result`
optionally supplies a result dictionary or JSON path; otherwise rank predicates
read the source's local `result.json`. Reading a result never recomputes it.

After preparation, explicitly open/sync, validate, build, activate, generate
candidates, compute metrics and solve the derived project through normal APIs.
Only explicitly configured source access nodes should remain connected roots
in a full hybrid study. Replacements do not freeze a solved source topology.

## Ordered first-match rules

For each original CSV row, apply the first rule whose predicates all match.
Replacements do not cascade. Unmatched rows keep their equipment. Tags compare
trimmed text case-insensitively, matching legacy rule behavior.

| Field | Meaning |
| --- | --- |
| `profile` | Required original device profile. |
| `replace_with` | Required replacement device profile in the merged inputs. |
| `name` | Optional report label. |
| `tags` | Optional ANDed exact matches on existing CSV columns. |
| `rank_lte` | Optional inclusive finite upper bound on the source solved rank. `lte` means less-than-or-equal, not a radio technology. |

Rank predicates require matching source interface identities and an unambiguous
single planned-interface rank for each affected device. Missing/unreachable
ranks do not match a numeric predicate; a later profile-only rule can catch them.
Multiple interface ranks are rejected rather than aggregated silently. The caller
must select the intended source result; identity checks do not prove an old
result's metric/settings are appropriate for a new engineering study.

```toml
[devices.lte_wisun_gateway]
kind = "router"
connected = false
can_route = true
interfaces = ["lte_client", "wisun_mesh"]

[[replacement.rules]]
name = "Upgrade satisfactory LTE clients"
profile = "lte_leaf"
rank_lte = 2.0
replace_with = "lte_wisun_gateway"

[[replacement.rules]]
name = "Move remaining LTE clients to Wi-SUN"
profile = "lte_leaf"
replace_with = "wisun_router"
```

The recipe may define/merge `scenario`, `antennas`, `antenna_library`, `interfaces`,
`devices`, `metrics` and `net.connectivity`. Tables merge by key; lists replace.
Device profiles must reference declared interfaces and antennas. Full semantic
validation and compilation remain on the server.

## Generated inputs and exclusions

Matched rows materialize the new profile's `kind`, `can_route`, `connected` and
initial `rank` defaults. An unconnected replacement has no finite initial rank;
source solved rank is never assigned to it. Site coordinates, mounting heights
and other CSV attributes are retained. Added columns preserve unmatched profile
defaults. The source CSV's declared path and profile column are retained.

The helper writes the derived `scenario.toml`, modified node CSV, declared
project-local companion inputs, a copy of `extension.toml`, and
`replacement_report.json`. The report records each assignment, source predicate
rank, rule index/name, changed count and hashes of source inputs, recipe and
consumed result. Symlink/traversal paths and conflicting output names are rejected.

This v2 tool **does not support** `[topology]`, installed/fixed-link conversion,
explicit candidate-edge import, rule-level `connected` or `rank` actions, copying
solved ranks, source/instance overrides, cache/output/session copying, or in-place
regeneration. These options are rejected, not ignored. Compatible cache reuse
across derived projects is a separate lifecycle operation, not implicit copying.

The legacy `ExtendedPlanningProject` and old example recipes retain their legacy
behavior until migrated; they are not the SDK v2 replacement contract.
