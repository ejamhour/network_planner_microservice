# Planning concepts and decisions

## Model hierarchy

A site is a physical location. A device profile defines equipment and its list
of interface profiles. Each interface defines technology, frequency, transmit
power and antenna profile. An antenna profile supplies installation defaults,
gain/model selection and tuning policy. A reusable model supplies the radiation
pattern, not the site's tuning policy.

With one device per CSV site, concrete IDs normally become `site:d0` and
`site:d0:i0`, `site:d0:i1`, in profile order. Graph links and placements address
interfaces; attached equipment addresses devices. One dual-radio device uses
one site row and a two-interface device profile. Do not duplicate site rows
merely to represent its second radio.

`connected=true` identifies initial network access. Device `can_route` and
interface `can_relay` define capabilities; they do not themselves connect a
floating device to the backbone. Replacement gateways can route but remain
unconnected until the solver finds access. Use actual access sites as roots.

## Candidates, costs and ranks

Candidates offer eligible links, not a solved network. Rules apply technology,
roles, distance and optionally sector geometry. Degree is applied after the
eligible graph is assembled, selecting nearest eligible serving interfaces per
unconnected interface. It is a parent-candidate quota, not a sector client limit
or the solver's `parent_set_size`. Router children do not consume that quota;
the retained undirected incident edge count need not equal degree.

Features describe the link/environment. A metric turns them and radio inputs
into an edge cost. The solver combines edge costs into path rank and chooses
parent alternatives. An edge score of 2 and a node rank of 2 describe different
things. A viewer threshold only colors/inspects links; `max_edge_metric` affects
solver eligibility. Request routing/capacity objectives explicitly; degree does
not model load capacity, and a metric does not automatically model interference.

## Planner choice

| Planning question | Planner |
| --- | --- |
| Which LTE tower/sector can serve existing clients? | Cell |
| Which links connect existing Wi-SUN or mixed-radio equipment? | Graph |
| Where should additional repeaters be installed on candidate poles? | Mesh |

Only one planner candidate graph is current in an active worker. Calling Graph
is not a prerequisite for Cell/Mesh. Switching planner candidate generation
replaces the current graph rather than creating parallel states.

## RF assumptions

Record frequencies in MHz, powers/gains in dBm/dBi, heights/distances in metres,
angles in degrees, and coordinates as latitude/longitude. Declare an appropriate
working CRS for projected coordinates. Missing geographic information is not
silently guessed from IDs. A sector with constant `gain_dbi` can filter angular
coverage but has no invented directional attenuation pattern.

Tuning currently searches azimuth geometrically for enabled Cell sector
profiles. It is not RF, capacity or multi-variable optimization. Recompute
metrics and solve after applied orientation changes. The metric's chosen feature
group must supply every descriptor used by every technology in that run.
