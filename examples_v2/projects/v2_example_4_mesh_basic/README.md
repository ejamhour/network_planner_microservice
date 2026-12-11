# Example 4 — two leaves, alternative POPs and optional repeater locations

Copel and `west_leaf_synthetic` require service. Guaíra and Itália are alternative
connected POPs in the same network problem. The synthetic western leaf at
(-25.432, -49.360), height 7 m, is a demonstration location, not surveyed inventory.
The ten original optional pole locations remain unchanged.

`metrics/terrain_hop_limit.toml` preserves the terrain-obstruction metric below
4000 m and assigns cost 1,000,000 above it. `params.max_hop_m` is an explicit
engineering constraint, not an equipment range claim. Both search and final
scoring use this metric; the segment acceptance threshold is 2.0. Full Features
are required for `terrain_peak.vv_0` and `dist_m`; this is not RSSI.

The original solved one-leaf baseline was preserved under
`.outputs/study-backups/` before modifying inputs. New builds also preserve old
generated artifacts through the standard opening helper. The original legacy
example remains unchanged. Notebook: `../../notebooks/v2_example_4_mesh_basic.ipynb`.


## Synthetic infrastructure for the second-leaf demonstration

`synthetic_demo_01` through `synthetic_demo_15` are invented optional installation
locations interpolated along the western-leaf–Guaíra corridor, roughly 600 m
apart. They are not surveyed poles and do not assert land access, structure
availability or installation approval. Their mesh_node radios use the existing
7 m height, 900 MHz equipment assumptions. The ten original pole records and
the original equipment/POP heights are unchanged.

Search permits up to 4 repeaters per path and 5 candidate paths. This is a
search budget, not a requirement to install every synthetic site. The solver
chooses among available locations using the unchanged terrain threshold of 2.0
and the documented 4 km maximum hop. No routes are fixed in advance.

A trial with a 20-repeater budget was interrupted because the current path
selector enumerates simple paths and becomes prohibitively expensive on the
expanded inventory. This reviewed example deliberately caps search at four
repeaters. Increasing the budget substantially requires a path-search performance
review; it is not a way to guarantee a feasible engineering result.

Both required leaves use `mesh_leaf` equipment and `mesh_leaf_radio` with
`can_relay=false`. Their initial generic radio profile allowed forwarding despite
the equipment's `can_route=false`; the explicit leaf profile prevents transit
through either customer. Optional repeater profiles retain forwarding capability.

## Validated live result

Both leaves are served. Copel uses synthetic_demo_05 → Torre → Guaíra. The
western leaf uses synthetic_demo_01 → Saturno → synthetic_demo_04 →
synthetic_demo_05 → Torre → Guaíra: five repeaters end-to-end, three of them
synthetic. The four-repeater search budget applies to each new attachment study;
a path may reuse previously served repeater infrastructure and consequently
contain more repeaters end-to-end. Both POPs remain rank-zero alternatives.

All 15 final candidate costs were computed; the largest selected link cost is
1.435 (target 2.0), and the longest selected projected hop is about 3755 m
(limit 4000 m). Both leaves are explicitly non-relaying and neither is used
as transit. Result/checkpoint/features and the pruned network are saved locally.

## Notebook phases and construction steps

1. Display `compiled_scenario.json` original sites only, labeling two roots and
   two non-relaying leaves. The pole inventory is not installed equipment.
2. Build Graph direct candidates from the original scenario, compute full
   metrics, solve at threshold 2.0 and save `studies/direct_baseline.json`.
3. Start Mesh construction with `max_rounds=1`; display the saved expansion
   summary and accepted network. Continue with a second one-study call.
4. After construction completes, build expanded Mesh candidates, score, solve,
   compare with the direct snapshot, and optionally prune unused repeaters.

A round is one required-interface study against eligible parents, not one
repeater. The summary shows selected parent, parent trials, cumulative steps,
pending interfaces and selected repeater count. A later study may reuse earlier
repeater infrastructure. Tab/view navigation is not iteration rollback.
The direct Graph build intentionally replaces old active Mesh execution and
restarts from original inputs; skip it when merely inspecting the saved final
network. Direct and expanded phases use the same radio/metric thresholds.
