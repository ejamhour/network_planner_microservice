# Hybrid phase 2

The cell-based example uses `extension_sql.toml` and the saved phase 1 network.
SQLite views and named sets select original equipment; ordered replacement actions
assign each instance at most once. Preview before preparing the derived inputs.

- Preferred LTE link metric > 3.5 or calculated unreachable LTE: GE Orbit router.
- LTE leaf with calculated rank < 2.0 and within 10000 m of a selected deficient
  device: dual-radio LTE/Wi-SUN gateway.
- Other equipment retains its original profile. There is no nearest-N selection.

`strong_lte` and `needs_new_tech_locations` are recipe-defined SQLite views,
not fixed SDK rules. Rank and preferred-link metric are different evidence.

All GE Orbit field devices and gateways can route and relay. Orbit RF
connectivity uses relay-to-relay, 10 km limit and degree 3. The solver may
select multihop routes through existing field devices; no sites are added.
The technology key is `ge_orbit`. The 915 MHz model retains the original
numerical demonstration assumptions, not validated GE Orbit specifications.
Preparation backs up previous phase 2 inputs and outputs. Phase 1 is unchanged.
