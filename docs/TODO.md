# Engineering TODO

- [ ] For the next release, move examples_v2 out of the Network source repository and package the notebooks, inputs and solved projects as a versioned bundle. Evaluate publishing it as a cisei-deploy release asset. Pin the bundle version and checksum in the deployment configuration, verify it during the Network Docker build and include it in the image. Test that Jupyter can still initialize a workspace through Network over the internal Docker network without a separate download, and that saved projects restore correctly.

- [ ] Review redundant candidate evaluation with `preserve_planned_links=True`. In E13_02 all 85 additional candidates had metrics. Of these, 66 connected interfaces already joined by a path of mandatory installed links. Check whether to exclude such pairs before degree selection and RF evaluation for single-parent planning. Keep candidates that can reconnect components or reuse new repeaters. Verify alternate-parent requirements and distinguish cached metrics from new Features calls.

- [ ] Design a single user sign-in through Planning SDK v2 for Network and Features. Review how interactive inspectors and Network workers acting on behalf of a user obtain scoped Features access, how each service verifies identity and permissions, and how expiry, renewal, logout and worker cleanup interact. Keep credentials out of notebooks, project artifacts and logs. Current worker registration tokens manage sessions and do not establish a shared user identity.

- [ ] Resolve inconsistent rank display in `VisNetworkView` and its interface details. In the saved e06 AGU solution, `rpl_nodes` contains an interface record with `rank=None`, while the matching `planned_nodes` record has the calculated route rank. For example, `AGU-S-GE-003:d0:i0` has solved rank `3.2325389136688036`, but inspecting its raw interface record can show **Rank: Unavailable**. This happens even for a device with only one interface; it is not explained by multiple technologies or parent selection. Trace rank serialization and viewer field selection, establish the authoritative solved-rank source, and display it consistently in interface details and saved-record inspection. Distinguish genuinely uncalculated/unreachable ranks from a stale empty field. Validate single-interface and hybrid/internal-link cases without changing routing semantics.

- [ ] Investigate directional asymmetry in the Features service. Identical physical links queried as A → B and B → A have produced different obstruction features and therefore different network metrics. Determine which feature calculations depend on direction and distinguish legitimate directionality from numerical or sampling errors. Keep this investigation separate from the Networking fix that preserves construction metrics.

  Reproduction reference from the e06 AGU study (recorded 2026-12-10):

  | Endpoint | Interface/node reference | Latitude | Longitude |
  | --- | --- | --- | --- |
  | A | `594216839` | -25.961576715061607 | -49.34147174582087 |
  | B | `922440330` | -25.928829915728272 | -49.35698586785162 |

  Query both directions with **900 MHz**, **7 m at each endpoint**, and the same full Features configuration. The service used for the recorded study was `http://192.168.100.29:8080`. Preserve the original cached records before refreshing them.

  | Saved feature / derived metric | B → A (construction) | A → B (final calculation) |
  | --- | --- | --- |
  | FSPL | 103.46 | 103.46 |
  | Diffraction delta | 0 | 0 |
  | Distance (m) | 3946.72 | 3946.72 |
  | Vegetation: core / fresnel / boundary | 0 / 0 / 79.38 | 0 / 2.5 / 100 |
  | Buildings: core / fresnel / boundary | 0 / 0 / 28.96 | 0 / 0 / 19.45 |
  | Derived network link cost | 2.7945778739407814 | 6.0126975207735045 |

  The derived cost crosses the example's cutoff of 4. This is a confirmed reproduction pair, **not a verified maximum across all links**. Compare all cached bidirectional pairs, identify the greatest discrepancy (state whether measured by raw feature or derived cost), and append that pair's coordinates and full request parameters here.

  Initial lead, not a confirmed root cause: local Features code in `geo_info.calculate_ribbon_deepness` uses `np.diff(distances, append=last)` and left-endpoint weighting, with zero weight at the last sample. This may make integration depend on sample direction. Verify the deployed version, reverse the same sample sequence, and investigate vegetation and building calculations independently. Reproduce first using stored data where possible; then add reversal-invariance regression coverage for features that should be symmetric.
