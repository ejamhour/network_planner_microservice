# E06-01 — AGU-S complete redesign, SDK v2

This is the from-inputs migration of `examples/projects/e06_agu_redesign`.
The cell and panel notebooks share this project and include manual link
inspection/replanning. Original legacy example inputs remain unchanged. The project has one root and
32 field radios, 39 attached devices and 22,078 optional pole candidates.
27 DA-serving radios are non-relaying leaves; five AMI-only radios may relay.

The E08-trained RSSI estimator and nonlinear metric are copied unchanged to
`metrics/e06_ge_rssi_rank.toml`. Full Features are mandatory: the estimator
uses FSPL, diffraction, vegetation and buildings. At -65 dBm or better the cost
is 1; at -80 dBm it is 3; below -80 it jumps above 6. Search target is 3.0;
final solve explicitly permits metric <=10 and retains up to three parents.
The viewer starts at threshold 3.0 and does not change solver eligibility.

Equipment traffic_units are synthetic: DA=1, AMI=5–20. They do not guide initial
construction. The final max_load_weighted_path score uses aggregate traffic
weight times link cost on the preferred tree; default_network averages served
attached-equipment path scores. These are not measured bandwidth or capacity.
Unserved devices are not included in the score average and must be inspected
separately. The gain-only YAGI representation invents no pattern/orientation.

Run `../../notebooks/v2_e06_01_agu_projeto_completo.ipynb`. Construction runs one
required-interface study per initial call; repeat while paused. The optional
manual proposal control has explicit Propose/Apply/Discard. Retry changes
preserve accepted state. Final candidate generation is blocked while paused.
Metrics are saved in batches of ten. Solve, pruning, path/network evaluation
and close are separate calls with durable delivery. No manual export of an
expanded TOML, CSV or result is necessary to resume.

The full real 32-radio construction is intentionally user-driven rather than
automatically launched by notebook migration. No legacy result is copied as if
it were a newly computed v2 result. Local baseline receipt/state files belong
to this project and are not shared with the independent prepared demonstration.
