# E07_01 — AGU-S vulnerability baseline

Run the v2 E07_01 notebook from examples_v2/notebooks. This independent Graph
study uses the E06_02 three-parent solution, restricted to the GE-051 branch,
GE-053 through GE-056, GE-048, GE-057 and the alternate exit via GE-041.

The 15 sites come from mesh_network.solution_nodes. The 17 explicit candidates
are the preferred and alternate parent pairs of those interfaces. The JSON
file contains their frozen E06 edge costs. The original RSSI formula is kept
for provenance. Recalculate costs if the radio configuration or geometry changes.

The nine equipment items have 38 synthetic traffic units. In the reference run
all nine are served. 11 of 17 single failures and 124 of 136 pairs disconnect
at least one item. No extra cellular interface is installed in this baseline.
