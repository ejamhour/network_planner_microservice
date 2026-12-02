# Example 2 — LTE 450 simulation (SDK 2.0)

Open [the cell-based notebook](../../notebooks/v2_example_2_lte_simulation.ipynb).
This migrates `examples/projects/example_2_LTE_simulation` into the v2 workspace;
the legacy project is unchanged. The CSV is byte-identical (86 clients, 5 towers).
The sole scenario-schema change is declaring `nodes.csv` through `[files].nodes`
instead of `[instances].source`. Fixed orientations, gains, transmit powers,
mounting heights and the embedded bidirectional link-margin metric are preserved.

Each tower has three 120-degree sectors. Radios use 450 MHz, 43/20 dBm tower/client
transmit powers and assumed 11/0 dBi sector/client gains. No sector tuning is
performed. The metric assumes -110/-115 dBm client/cell required receive powers,
3 dB system loss, 6 dB clutter allowance and 10 dB fade reserve. The lower uplink/
downlink reserved margin determines `max(1, 2 - margin/10)`. This is a static,
exploratory direct-link study, not an interference, capacity or throughput model.

The editable metric reference is [lte450_link_margin.toml](../../metrics/lte450_link_margin.toml).
The active spec is embedded in `scenario.toml`; editing the reference alone has
no effect. Reopen/rebuild after changing the project spec. Costs above 2 remain
solver-eligible by default; the viewer's threshold 2 only classifies displayed
links. One preferred parent is retained, matching the original notebook.

SDK 2.0 saves announced outputs under this project: `compiled_scenario.json`,
`result.json`, and feature/planning outputs beneath `outputs/`. No legacy cache,
credentials or solved output is copied as part of this source migration. A future
`_panel` notebook will open this same v2 project and use the same identity/files.

Metrics use batches of 20, 300 s Features requests, and a 1900 s SDK HTTP timeout.
The networking hub may need `PLANNING_WORKER_REQUEST_TIMEOUT=1800` for slow batches.
Both services must be reachable. Cache and checkpoints are delivered per batch;
interrupted delivery must be recovered before repeating an operation.

The notebook selects `feature_group="terrain_propagation"` for its metric calls.
This uses DTM-only extraction and an automatically isolated feature-cache identity;
previous full-feature caches are retained. Restart metric batches at offset zero
after changing groups. The updated Features service must be running.
