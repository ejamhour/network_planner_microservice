# Installed network diagnosis — E09

SDK v2 opens the standard Graph project and preserves the explicit candidates.
Compute full metrics and solve with one parent and no cost cutoff. Use
`project.graph.installed_diagnosis()` followed by `diagnose(threshold=-80.0)`.
The threshold is used for classification only.

`POST /calibration/diagnose` accepts a version 1 recipe, threshold and five
UTF-8 JSON file contents under files (compiled_scenario.json, result.json,
features.json, measurements.json and model.json). The SDK assembles the raw
cache from the published feature chunks. Network checks the solved parents,
matches directed observations, evaluates the supplied model and returns
the enriched cache as artifact and evaluation.json as report. The installed
section contains links by link_id, paths by interface ID in child-to-POP
order, category counts, skipped_internal_records and input hashes. Multiple
samples remain separate. An unmeasured RF link has a prediction_only value when its raw features
are available and unambiguous. Otherwise its status is unavailable. The original graph result retains its computed routing cost.

The user supplies scenario.toml and nodes.csv, optionally prepared with AI
assistance. They define equipment, interfaces, access, positions and links.
Measurements never create topology. Each installed connection in
net.candidate_edges has a unique link_id, src, dst and kind.

Use the [common measurement JSON v1](features.json.md). Include link_id,
tx.interface_id and rx.interface_id for diagnosis. Observation id identifies
a unique sample. Multiple samples may share link_id. Validate site names,
interface ownership, link identity and direction. Reject mismatches.

For BRO-S the parent transmits (src, tx) and the child receives (dst, rx).
Routes to the backbone run in reverse. Match features in measurement direction.
Preserve internal connections in paths and exclude their placeholder readings
before RF feature matching. Missing measurements are not zero. Distinguish
predictions without measurements from unavailable predictions.

Use the [trained E08 model JSON](baseline.json.md) without refitting.
Supply it inside the consuming project using a project-relative path.
Use its target, unit and direction with the threshold chosen for this study.
The planning TOML serves a different purpose. Keep end-to-end path measurements
separate from hop observations.

The original [BRO-S observations](../examples/data/e09/hop_metrics.json)
include 22 RF and two internal back-to-back records.


## E13 engineering review

The original AGU-S input forest has 65 radios, 59 RF links, five internal
connections and 39 attached devices. The 57 field observations exclude two
invalid zero readings. The original E10 inputs remain unchanged.

`POST /calibration/reconfiguration` accepts project name, result and evaluation
JSON strings, requests (link_id and mode link or subtree), and explicit
repeater_devices. The server identifies suggestions, affected connections,
protected equipment, radios eligible for removal and disconnected interfaces.
Only RF links can be selected directly. Subtree review includes all downstream
connections. Eligibility alone never removes a radio.

Use `diagnosis.review_reconfiguration(layout="rank")` to preview. Confirmation
resubmits the selection with its expected_source. The SDK saves the validated
version 2 cisei-network-reconfiguration document to reconfiguration.json.
`diagnosis.load_reconfiguration()` revalidates it against the source graph
and inventory. No selection is saved by executing all notebook cells.
The replanning stage is separate and currently accepts link mode only.
