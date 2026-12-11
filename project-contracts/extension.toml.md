# Legacy CSV equipment replacement recipe (SDK v2 compatibility)

For **new studies**, use [Existing-network SQL replacement](replacement-sets.md).
It selects canonical equipment instances through SQLite views/sets and uses
`[[replacement]] from_set, replace_with`. The legacy `[[replacement.rules]]`
shape below remains implemented for compatibility with earlier CSV workflows;
it is not the model used by the migrated example 3. Do not mix these shapes.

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
empty, or contain the recipe and its declared metric files. Preparation may be
rerun when the computed derived inputs match the existing study; only the report
is regenerated. For changed inputs, use a new destination or explicitly pass
`reapply=True`. Reapplication stages and validates authoring first, backs up
replaced input files plus prior compilation/result/output files under
`.outputs/replacement-backups/`, and publishes the new inputs. A failed
publication restores the previous files. Session metadata, delivery records and
unrelated project files remain in place. The report includes
`previous_project_backup`. Reopen/sync/build/activate the project afterward;
previous generated results are no longer current. `result`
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
| `rank_lt` | Optional strict finite upper bound on source solved rank. |
| `rank_gt` | Optional strict finite lower bound on source solved rank. |
| `rank_gte` | Optional inclusive finite lower bound on source solved rank. |
| `rank_unreachable` | Optional boolean matching an absent/nonfinite source rank when true, or a finite rank when false. Use separately from numeric rank bounds. |
| `nearest` | Optional gateway-selection table: `target_profile`, positive integer `count`, and positive finite `limit_m`. |

Rank predicates require matching source interface identities and an unambiguous
single planned-interface rank for each affected device. Missing/unreachable
ranks do not match a numeric predicate; use an explicit `rank_unreachable = true`
rule to handle them. Numeric bounds in one rule are ANDed.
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
name = "Strong LTE: gateway eligible"
profile = "lte_leaf"
rank_lt = 1.5
replace_with = "lte_wisun_gateway"

[[replacement.rules]]
name = "Insufficient LTE: Wi-SUN leaf"
profile = "lte_leaf"
rank_gt = 3.5
replace_with = "wisun_leaf"

[[replacement.rules]]
name = "Unreachable LTE: Wi-SUN leaf"
profile = "lte_leaf"
rank_unreachable = true
replace_with = "wisun_leaf"
```

The `wisun_leaf` profile must define non-routing equipment and a non-relaying
Wi-SUN interface. With these example thresholds, finite ranks from 1.5 through
3.5 retain their original LTE-only profile. There is no unconditional fallback.
Strong LTE identifies gateway eligibility; the rules do not optimize gateway
placement or validate aggregated traffic capacity.

## Nearest-N gateway selection

Add this table to the gateway rule to convert only useful eligible sites:

```toml
[replacement.rules.nearest]
target_profile = "wisun_leaf"
count = 2
limit_m = 3000.0
```

Ordered predicates first determine tentative equipment assignments. For each
target assigned `target_profile`, select up to `count` nearest sites tentatively
matched to this gateway rule, within `limit_m`. Convert the union of selections
once per site. Unselected eligible gateways retain their original input row and
profile; they do not fall through to another replacement rule. Targets cannot
depend on a rule that also uses nearest selection, avoiding circular selection.

Distances use CSV latitude/longitude and the great-circle formula with mean
Earth radius 6371008.8 m; this is a proximity screen, not a propagation model.
Coordinates must be finite and in range. Zero-distance RF pairs are excluded.
Equal distances are ordered by site ID for deterministic reruns. No extra SDK
geospatial dependency or server call is required. Planner distance/sector rules
and radio metrics remain authoritative for actual candidate links and quality.

`replacement_report.json.gateway_selection` records eligibility/selection counts,
selected leaf/gateway pairs and distances, plus targets with fewer than N
neighbors. Shortages include distance to the nearest eligible gateway even if
it lies outside the limit. Missing neighbors are reported, never substituted
by a weaker or more distant gateway. Nearest-N is not global placement or
aggregated bandwidth optimization.

The recipe may define/merge `scenario`, `antennas`, `antenna_library`, `interfaces`,
`devices`, `metrics` and `net.connectivity`. Tables merge by key; lists replace.
It may also declare `[files.metrics]`, mapping technologies to project-local
metric TOML files beside the recipe. These files are copied into the derived
project and replace inherited inline metrics for the same technologies; declaring
both forms for one technology in a recipe is rejected.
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
implicit replacement of existing study inputs. Explicit `reapply=True` is the
backed-up regeneration path described above. Unsupported options are rejected,
not ignored. Compatible cache reuse
across derived projects is a separate lifecycle operation, not implicit copying.

The legacy `ExtendedPlanningProject` and old example recipes retain their legacy
behavior until migrated; they are not the SDK v2 replacement contract.
