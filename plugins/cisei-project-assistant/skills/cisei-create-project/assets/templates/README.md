# Synthetic starter studies

Copy a complete starter to a new workspace/project location; do not execute
inside the installed plugin. Replace fictional sites and assumed equipment with
the user's data. These are examples, not validated real-world coverage designs.

| Starter | Use | Starting inputs |
| --- | --- | --- |
| `lte/` | Cell LTE 450 study | One tower sector and three fictional clients. |
| `wisun/` | Graph Wi-SUN multi-hop among existing sites | One access gateway, two routers and one leaf. |
| `hybrid/` | Two-phase LTE then equipment replacement/Graph | `phase1/` LTE inputs and `phase2/extension.toml` plus its Wi-SUN metric. |

Assumed frequencies are LTE 450 MHz and Wi-SUN 915 MHz. Sector gain is constant
11 dBi with 120-degree angular filtering, not a measured pattern; azimuth is
90 degrees and `auto_tune=false`. LTE powers are 43/20 dBm and Wi-SUN 23 dBm.
Heights are 30 m for access and 7 m for clients. Link-budget metrics use assumed
receiver requirements and loss reserves; review their parameter files.

For LTE template execution use Cell `sector_aware=True`, `limit_m=2000`,
`degree=3`. Candidate rules are not embedded in that Cell scenario. The
farther client is intentionally outside the LTE distance cap, so a partial
LTE result is expected. `terrain_propagation` satisfies the included metrics.
The Wi-SUN Graph scenario uses its declared rules and limit/degree values.

Hybrid phase 2 is initially recipe-only: do not call project sync/build on it
before preparation. Solve phase 1 and save its result, then run SDK-only
`prepare_derived_project(phase1_path, phase2_path,
recipe=phase2_path / "extension.toml")`. Rank <= 2 promotes eligible LTE leaves
to floating dual-radio gateways; the remaining LTE leaves become floating
Wi-SUN routers. This is a simple fallback teaching model, not optimized gateway
selection. The contract describes newer finite-range/unreachable and nearest-N
choices for more selective revisions.

After reviewing assignments, open/sync phase 2, optionally transfer raw phase-1
features, then build/activate and regenerate the complete Graph. Use its metric
files, which have compatible terrain dependencies. No source solution is fixed
into phase 2 and no replacement node becomes a root merely by changing profile.

Real Features extraction requires reachable services and geographic datasets.
The package validation uses deterministic synthetic features to test technical
compilation/planning behavior; it is not a propagation/coverage validation.
