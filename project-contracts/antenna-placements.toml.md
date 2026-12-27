# Antenna placements per interface

Installation data accompanies device and antenna profiles. Each placement addresses one **interface ID**, allowing two
radios on one device to have different antennas, heights and orientations.

## Ordered working layers

This is the target contract for Graph, Cell and other placement consumers.
These rules supersede the legacy
single-override, reset and export behavior described below.

| Project-relative file | Role |
| --- | --- |
| Input declared in `scenario.toml`, typically `antenna_placements.toml` | Permanent baseline, level 0 |
| `outputs/antenna_placements_001.toml` | First working change, for example directional pointing |
| `outputs/antenna_placements_002.toml` | Next working change, for example omni shadows |

### Compilation and comparison

- Level 0 resolves the normal project inputs and defaults, including the
  optional placement input. Only numbered files directly under `outputs/`
  are working layers. Use positive decimal numbers padded to at least three
  digits. Zero is reserved. Reject duplicate numeric levels and malformed
  numbered names. Gaps are valid. Never renumber surviving files.
- Compile all synchronized layers by default, in ascending numeric order.
  An explicit level N includes all layers numbered at most N. The level
  is a cutoff, not a count. For example, with 001 and 003 present, level 2
  includes only 001. With no layers, the default equals level 0.
- Each layer uses the same placement TOML syntax and contains only changed
  fields. Merge by interface ID and then by field. Later values win, including
  explicit zero and false. Omitted fields retain their earlier values.
  Validate references and effective settings on the server. Fail without
  publishing partial changes if the requested configuration is invalid.
- Gain comparisons can select a level without changing the active compilation,
  files, metrics or solution. The same baseline and layer files reproduce
  each comparison. No saved gain snapshots are required.

### Working changes and synchronization

Preview leaves the configuration unchanged. Applying an accepted change
publishes a new delta at the highest existing number plus one (001 initially).
Never overwrite an existing layer. The server validates the proposal against
the current configuration and rebuilds the working configuration. The SDK
delivers the numbered file to the workspace. Users may also author or edit
layers locally. The server never rewrites a permanent source file.

On explicit synchronization the SDK sends the complete working-layer inventory
with file identities separately from permanent inputs. An empty inventory
clears working layers. An omitted inventory is not a deletion request.
The server must reconcile additions, edits and deletions before recompiling.
Removing the last layer undoes that step. Removing any intermediate layer
retains later deltas. Removing all layers resets the working configuration.
A local edit alone does not mutate an already active server session.

Record the baseline identity and ordered layer numbers and hashes used for
compilation. Rebuild affected candidates and invalidate dependent proposals,
costs and solutions when the effective configuration changes. Reuse compatible
raw geographic features. Recovery must never resurrect deleted layers or
replace newer edits with a checkpoint or an earlier delivery.

### Optional consolidation

1. On explicit request the server resolves the baseline and all synchronized
   layers into one reusable placement input using original profile IDs.
   The SDK verifies that the local files still match the reviewed versions.
2. Before replacement, the SDK creates a fresh backup set under
   `backups/<unique-id>/`, preserving relative paths and exact bytes of the
   baseline and every layer. Preserve the original scenario declaration if
   it must change and record an absent baseline. Never overwrite a backup
   on reopen, repeated edits or subsequent consolidation.
3. The SDK writes the merged input, declaring it if needed, and removes only
   the included layers. Synchronize and compile at level 0. Verify that the
   effective installation is unchanged. Stage changes so a failed backup
   leaves sources untouched and a failed consolidation can be rolled back.
   Do not report success until verification completes.
4. After consolidation, reset returns to the new baseline. Recovering the
   previous baseline and layers requires the matching backup set.

There is no separate export step. Archive the files using ordinary file
management. Neither `outputs/applied_antenna_placements.toml` nor the old
unnumbered snapshot participates in layer discovery. On synchronization SDK2
backs up a legacy override under a unique backup directory and migrates its
exact bytes to layer 001. Conflicting copies must be resolved explicitly.
Restoration accepts a legacy compilation only when the sole layer is 001
and its hash matches the legacy override. When the layer inventory changes,
skip the obsolete compilation and dependent planning state, restore compatible
features and rebuild from synchronized files. Preserve the
originals and verify equivalent placements before retiring them.

## Project files

Declare the input file explicitly in scenario.toml:

```toml
[files]
antenna_placements = "antenna_placements.toml"
```

Legacy adjacent-file discovery remains supported by the builder/old SDK. The
earlier source declaration is also supported; do not declare both forms:

```toml
# In scenario.toml
[antenna_placements]
source = "installations/antennas.toml"
```

```toml
# In antenna_placements.toml, or the referenced file
[placements."AGU-S-GE-003:d0:i0"]
antenna_id = "ge_radio_2"
mount_height_m = 9.0
azimuth_deg = 125.0
downtilt_deg = 2.0

[placements."AGU-S-GE-015:d0:i0"]
mount_height_m = 8.0
```

`antenna_id` references an entry in the scenario's antenna catalog, including
any library-backed pattern/model already configured there. It does not create
a new antenna model. See the [antenna library reference](antenna-library.yaml.md)
for model definitions. A table can contain any subset of placement fields.

The first entry replaces the selected antenna and overrides its orientation
and mounting height for that interface only. The second keeps its original
antenna and changes only its installation height. Other interfaces, including
other interfaces of the same device, retain their existing values.

## Fields and fallback

- `antenna_id`: optional catalog reference; omission retains the interface's
  existing antenna. Antenna characteristics then default to this selected model.
- `mount_height_m`: optional nonnegative per-interface mounting height. Omission
  retains existing interface/device/CSV behavior; other radios are unaffected.
- `azimuth_deg`: boresight in degrees, clockwise from north. Zero is a real,
  explicit north-facing direction, not a marker for unknown orientation.
- `downtilt_deg`: installation tilt in degrees, positive downward. `tilt_deg`
  is an accepted alias; specifying both is rejected.
- `beamwidth_deg`: optional sector width, greater than zero and at most 360.
- `shadow_opposite`: optional boolean on an antenna profile or placement.
  When true, the shadow center follows the current boresight at
  `(azimuth_deg + 180) % 360`. An unset azimuth leaves this shadow inactive.
  North (0 degrees) gives a south-facing shadow (180 degrees).
- `shadow_azimuth_deg`, `shadow_width_deg`, `shadow_loss_db`: installation
  modifiers supported by the existing antenna evaluator. Width is in (0, 360];
  loss is nonnegative dB.

### Shadow direction and rotation

For a library-backed directional antenna, the following profile places the
shadow at 225 degrees. It follows later rotations, independently of whether
the profile allows automatic tuning.

```toml
# scenario.toml
[antennas.pop_sector]
kind = "sector"
model_id = "commscope_rv_65s_fvb"
azimuth_deg = 45.0
shadow_opposite = true
shadow_width_deg = 60.0
shadow_loss_db = 6.0
```

```toml
# antenna_placements.toml
[placements."POP:d0:i0"]
antenna_id = "pop_sector"
azimuth_deg = 270.0
shadow_opposite = true  # Shadow at 90 degrees

[placements."POP:d0:i1"]
antenna_id = "pop_sector"
shadow_azimuth_deg = 0.0  # Fixed north, even after rotation
```

A placement can replace either inherited direction mode with the other.
Setting `shadow_opposite = false` disables an inherited opposite shadow.
It leaves an explicit shadow direction intact. A single table cannot set
both `shadow_opposite = true` and `shadow_azimuth_deg`. Export preserves
the boolean instead of freezing a derived azimuth. With neither direction
configured, the evaluator applies no shadow. The rectangular sector defaults
to 60 degrees wide and 8 dB loss. Fixed-gain profiles retain constant gain.

During compilation, omitted orientation/shadow fields use the selected antenna
profile, and omitted height retains the interface/device value. Loading a saved
`compiled_scenario.json` restores its saved values and does not read or reapply
the placement file. After changing placement inputs, run `build_scenario()`
again and load the newly compiled scenario. Each build starts from the source
files, not the previous compiled artifact.

The existing SDK can also reimport an expanded TOML beside a placement file.
That compatibility path is distinct from loading compiled_scenario.json and
remains for later review.

With no reference and no
conventional file, loading follows the previous path unchanged. An empty
`[placements]` table is also valid. A declared file that is missing, a file
outside the project, an unknown interface or antenna, unsupported fields,
nonfinite values and malformed entries raise errors. There is no silent
fallback for invalid data. Disabled interfaces remain eligible for installation
metadata and remain disabled.

For a fixed-gain antenna without a library pattern, gain evaluation remains
constant: setting azimuth alone does not invent a directional radiation
pattern. Existing sector filters continue to use the resolved antenna's
azimuth and beamwidth. Missing orientation is not populated by this extension;
existing model behavior remains unchanged. Record measured installation data
when it becomes available, particularly for AGU's legacy YAGI antennas.

## Resolution and persistence

The original SDK loader and server scenario builder apply placements after
CSV/profile instantiation and enabled-state overrides. SDK v2 uploads raw files;
the server compiles them into compiled_scenario.json. A shared antenna profile is never edited: orientation overrides produce
isolated effective catalog entries associated with their interface. Their
metadata records the interface and base antenna ID. These entries and
per-interface heights survive canonical scenario export and reload without
the external file. Construction snapshots, expanded scenarios and final
solutions therefore remain portable.

Derived CSV-based projects copy the source placement file into their own
folder and track its hash. If a replacement removes a referenced interface,
preparation fails until the installation mapping is reviewed. This feature
does not run a tuning search or replace equipment merely by applying a file.

AGU's new project includes an empty placement table: its initial RF inputs
remain unchanged. Installation data and automatic selection will be added
separately when available.

## Profile-controlled auto-tuning

auto_tune is an optional antenna-profile boolean in scenario.toml, default false.
It belongs neither to the radiation-model library nor to placement entries.
The key is `auto_tune`, not `auto`. Existing placement files and model-library
formats require no migration. Older profiles that omit the flag remain fixed
when an automatic tuning operation is requested.
Two profiles may select the same model with different policies:

```toml
[antennas.sector_fixed]
model_id = "commscope_rv_65s_fvb"
kind = "sector"
azimuth_deg = 90.0
beamwidth_deg = 65.0
auto_tune = false

[antennas.sector_auto]
model_id = "commscope_rv_65s_fvb"
kind = "sector"
azimuth_deg = 90.0
beamwidth_deg = 65.0
auto_tune = true
```

The device/interface selects antenna_id normally. If a placement supplies
antenna_id, that profile controls tuning. Placement fields override defaults
field by field and become the starting configuration. Explicit values do not
implicitly lock a tunable profile. Fixed profiles remain fixed during tuning.
The software obeys this policy without asking for repeated confirmation.

Current Cell tuning searches one common azimuth delta for eligible interfaces
per site; fixed interfaces contribute to coverage but do not rotate. It remains
a geometric coverage/load-balancing heuristic, not RF optimization. The flag
does not invent automatic tilt/height/beamwidth/shadow tuning or trigger tuning
during compilation. Current support is Cell azimuth tuning only. Explicit
prune_empty is separate equipment removal, not enabled by auto_tune; its default
remains false. Users can still edit fixed placements explicitly through inputs.

### Legacy Cell application (pending migration)

After Cell candidate generation, `project.cell.tune_sectors(apply_rotation=False)`
previews suggested rotations. `project.cell.apply_sector_orientations()` searches
for eligible changes, writes the generated overrides to
`outputs/applied_antenna_placements.toml`, and recompiles. The existing
`project.cell.tune_sectors()` call also applies by default through this path.
`project.cell.remove_sector_orientations()` removes the generated file and
recompiles from the original inputs.

The compiler merges baseline input placements with the generated overrides
field by field. The generated file takes precedence for the azimuth fields it
contains. The compiled scenario records the file's hash. Apply and Remove rebuild
candidates and invalidate the previous link costs and solution. Matching raw
Features requests still reuse the cache. The SDK receives the new compilation
and the generated file or its removal with the operation's outputs. The planning
checkpoint resumes this compilation.

## Legacy generated placement output (pending removal)

Output uses the same [placements."<interface_id>"] syntax as input. It is a
complete effective snapshot of every antenna-bearing interface, including
unchanged/disabled interfaces, with orientation/shadow/beamwidth and mounting
height where known. Unknown values are omitted; explicit zero is preserved.
antenna_id references the original selected scenario profile, not a generated
__placement_* ID. Model/default/policy definitions remain in the scenario.

The library exposes effective_placements(scenario) and
save_placements(scenario, output_path) in cisei_lib.project_io.placements.
The latter atomically writes TOML to an explicit destination. Pass a planner's
graph.scenario for its effective configuration. Export contains applied settings,
not every search candidate or unapplied suggestion.

POST /{user_id}/projects/{project_id}/antenna_placements/export requires session
and project tokens and current active inputs. It writes the separate server file
outputs/antenna_placements.toml and returns valid, stage=placement_export, issues,
input identity, file and TOML content. A synchronized input at that output path
is protected: the operation returns placement_output_is_input instead of
overwriting it. Storage failures remain HTTP errors.

SDK v2 project.export_placements() requests server output.
project.save_placements(path=None) also saves it locally, defaulting to the same
outputs/antenna_placements.toml path, and adds local_path to the report. This is
output IO on Project; Cell tuning remains on project.cell. Input placement files
and scenario.toml are never implicitly rewritten or promoted.

For another run, explicitly copy/promote the output to an input path, reference
it in [files].antenna_placements, sync and recompile. The receiving scenario must
provide the same selected profiles and interface IDs. For Mesh-created equipment,
carry the generated node/device definitions too: placement export does not add
missing nodes. The full effective export is for inspection or explicit promotion.
Only the reserved applied-override file is a generated compiler input. Profiles
that retain auto_tune=true may be adjusted again in later tuning; select a fixed
profile when the installation must remain fixed. There is no hidden lock.

## Directional pointing proposal

After activation and Graph candidate generation, call
`POST /projects/{project_id}/graph/tune-directional-antennas` through the
normal authorized worker operation protocol. The SDK equivalent is:

```python
proposal = project.graph.tune_directional_antennas(
    targets={"leaf:d0:i0": "parent:d0:i0"}, adjust_downtilt=True)
```

Omit `targets` to select active directional interfaces with exactly one distinct
installed RF neighbor. Both edge directions count. Internal links and duplicate
directions do not increase the count. Each splitter branch is independent.
The installed topology must use parent-to-child edges marked
`origin = "installed_network"`. Explicit pairs can include relays. Each
source must be directional and have one compatible, distinct RF peer.
Only the source is pointed. Angles are clockwise from grid north and
positive downward for tilt. False preserves the existing tilt. For 3D,
Network uses terrain plus platform and mounting heights, or a signed
computed link angle if both terrain elevations are absent. Otherwise it
samples missing terrain in a batch using the configured Features service
(optional `geo_base_url` and `geo_timeout`). No propagation computation is requested.

On success, `targets` lists the selected pairs, `changes` contains only
the new angles, and `content` is the complete proposed placement TOML.
The operation does not change inputs, active placements or solutions.
Review the proposal before applying it.

### Legacy directional application (pending migration)

The server assigns a project-scoped
`proposal_id` and records the input revision and compilation hash. Apply by ID
to reuse the exact reviewed angles without a second terrain request.

```python
applied = project.graph.apply_directional_antennas(proposal["proposal_id"])
# To undo generated directional changes later:
reset = project.graph.reset_directional_antennas()
```

The worker accepts `POST /projects/{project_id}/graph/directional-antennas/apply`
with `{"proposal_id": "<preview operation ID>"}` and
`POST /projects/{project_id}/graph/directional-antennas/reset` without a body.
Unknown, failed, unrelated and stale previews cannot be applied. On success,
the server merges the approved fields into `outputs/applied_antenna_placements.toml`,
recompiles and rebuilds Graph candidates. An azimuth-only change retains an
existing tilt. The SDK delivers the new compilation, checkpoint and placement
files for later restore. Recompute metrics and solve again before using routes.
Source TOML files and reusable propagation features are preserved.

Reset clears generated directional settings across the project, including
earlier applications. It keeps independent sector overrides and restores
the source placements. It does not undo just the latest application.

## Graph omni pole shadow tuning

The following SDK v2 example shows the legacy apply and reset calls.
The ordered working layers contract above governs their replacement.

```python
preview = project.graph.tune_omni_antennas(shadow_width_deg=60, shadow_loss_db=8)
if preview["valid"]:
    print(preview["shadows"])
    # After reviewing the proposal
    project.graph.apply_omni_antennas(preview["proposal_id"])
    # To restore the original omni settings later
    project.graph.reset_omni_antennas()
```

Graph POST routes are `tune-omni-antennas`, `omni-antennas/apply` and
`omni-antennas/reset`. Apply accepts only a current omni proposal ID.

By default, Graph selects active patterned omnis with installed RF neighbors
in either direction. Internal connections are excluded. To specify neighbors,
pass `targets={source_id: [peer_id, ...]}`. Optional
`weights={source_id: {peer_id: weight}}` assigns nonnegative costs, default 1.
Each source minimizes shadowed weight, then neighbor count, then maximizes
angular clearance. Equal azimuths retain independent neighbor weights.

Explicit width and loss override source settings for the proposal. Missing
values default to 60 degrees and 8 dB. The current installation has zero
shadow loss when no shadow direction is configured. The proposal sets an
explicit shadow direction and disables shadow_opposite. Each source report
in `shadows` includes neighbor bearings, before and after losses, local gain
changes in dB, affected IDs and minimum boundary clearance. To inspect both
ends together, call prepare_metric_inputs after applying. Reset preserves
directional pointing. Recompute costs before solving again.
