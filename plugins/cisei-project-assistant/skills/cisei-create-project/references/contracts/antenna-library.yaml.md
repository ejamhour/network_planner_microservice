# Antenna model library

Use reusable antenna models from the catalog bundled with the network service
or scenario-local definitions. The interface's
`antenna_id` selects a scenario antenna profile. That profile's `model_id`
selects the model.

## SDK v2 external antenna libraries

Reference a YAML or JSON file in the project. For a shared library in the
SDK workspace, use `../../antennas/custom.yaml` from a project under `projects/`.

```toml
[files]
antenna_library = "antennas/custom.yaml"
antenna_placements = "antenna_placements.toml"

[antennas.field_radio]
kind = "omni"
model_id = "custom_omni"
```

An illustrative azimuth-invariant pattern with a vertical cut in
`antennas/custom.yaml` looks like this.

```yaml
version: 1
antennas:
  - id: custom_omni
    type: omni
    patterns:
      - frequency_mhz: 900
        max_gain_dbi: 8.15
        attenuation:
          0: {-90: 30, -15: 6, 0: 0, 15: 6, 90: 30}
```

The SDK syncs the file. The server validates its contents and includes
the model definitions in the compiled scenario. After library edits, sync,
validate, rebuild and activate. The built-in catalog is unchanged.

Existing inline `[[antenna_library.antennas]]` definitions remain supported.
Choose one source per project. Declaring both sources fails validation.

`auto_tune` belongs to the antenna profile and defaults to false. See the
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
