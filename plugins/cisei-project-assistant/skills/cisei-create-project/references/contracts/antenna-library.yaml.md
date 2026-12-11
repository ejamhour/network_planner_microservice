# Antenna model library

Use reusable antenna models from the catalog bundled with the network service
or scenario-local definitions. The interface's
`antenna_id` selects a scenario antenna profile. That profile's `model_id`
selects the model.

## SDK v2: embedded model definitions

SDK v2 uploads raw scenario inputs and the server loads their models. For a
custom model, embed the library in `scenario.toml`:

```toml
[[antenna_library.antennas]]
id = "custom_omni"
type = "omni"

[[antenna_library.antennas.patterns]]
frequency_mhz = 450.0
max_gain_dbi = 3.0

[antennas.lte_terminal]
model_id = "custom_omni"
auto_tune = false
```

Then explicitly sync, validate, build and activate the project before generating
candidates and computing metrics. Built-in model IDs need no embedded copy.
The server currently does not accept `antenna_library` as a `[files]` compiler
role. Listing a YAML path there can transfer bytes but validation/build rejects
the unsupported role; it does not load the library.

`auto_tune` belongs to `[antennas.<profile>]`, defaults to `false`, and is not a
model-library or placement field. It permits explicit Cell azimuth tuning;
it does not run a search during sync/build. See the
[placement and tuning contract](antenna-placements.toml.md#profile-controlled-auto-tuning).

## Legacy SDK: external YAML/JSON

The preserved `cisei_planning_sdk` supports
`session.upload_configuration(antenna_library="custom_omni.yaml",
antennas={"lte_terminal": {"model_id": "custom_omni"}})`. This is an old SDK
operation, unavailable on an SDK v2 `Project`. The library fields below describe
both the external document and the embedded `antenna_library` table.

## Library fields

| Field | Meaning |
| --- | --- |
| `antennas` | Required list of model definitions. |
| `id` | Required model ID, unique in the library. |
| `vendor`, `model`, `type`, `use` | Optional model metadata. `type` defaults to `unknown`. |
| Model `frequency_mhz` | Optional two-value frequency range in MHz. |
| `patterns` | Supply at least one pattern for a model used in gain calculation. |
| Pattern `frequency_mhz`, `max_gain_dbi` | Required reference frequency and peak gain for each pattern. |
| `band_mhz` | Optional two-value frequency band. The evaluator prefers a pattern whose band contains the link frequency, then selects the closest reference frequency among eligible patterns. If no band matches, it uses the closest reference frequency overall. |
| `attenuation` | Optional table in dB, keyed first by azimuth offset and then by elevation offset, both in degrees relative to boresight. The evaluator interpolates and subtracts attenuation from peak gain. With no attenuation data it uses peak gain in all directions. |
| `provenance`, `note` | Optional pattern metadata. |

See the [workspace library example](https://github.com/ejamhour/network_planner_microservice/blob/main/examples/antennas/custom_omni.yaml)
for a model with one frequency and a constant gain. For a simple scenario
you can also set `gain_dbi` directly on a scenario antenna profile.

Mount height, installed azimuth, downtilt, and pole shadowing describe the
installation. See the [per-interface placement reference](antenna-placements.toml.md).
