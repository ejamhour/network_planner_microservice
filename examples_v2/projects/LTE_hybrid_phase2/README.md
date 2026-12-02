# Hybrid phase 2

Replacement uses two independent source-LTE rank thresholds:

- Rank < 1.5: eligible for a dual-radio gateway; convert only sites selected among
  the nearest two eligible gateways within 3 km of a deficient Wi-SUN leaf.
- Rank from 1.5 through 3.5: retain the original LTE-only leaf.
- Rank > 3.5, or unreachable: terminal Wi-SUN leaf.

Rules are ordered and first-match; there is no unconditional fallback. Gateway
eligibility is a quality criterion, not an aggregated bandwidth capacity check.
Unselected eligible sites keep LTE-only equipment. The replacement report lists
nearest-N selections and leaves without enough eligible neighbors.

The Wi-SUN topology connects dual-radio LTE/Wi-SUN gateways to terminal
`wisun_leaf` devices. Leaves have `can_route = false` and their Wi-SUN
interface has `can_relay = false`.

The Wi-SUN connectivity rule uses `source = "relay"` and
`destination = "non_relay"`. There are no Wi-SUN RF links between two gateways
or between two leaves. Gateways keep internal connections between their own
LTE and Wi-SUN interfaces; the LTE RF rule connects them to the existing towers.

After changing these inputs, reopen/sync/build/activate phase 2 and regenerate
candidates, metrics and the solution. Saved results from the previous routing
topology must not be reused as the current solution.
