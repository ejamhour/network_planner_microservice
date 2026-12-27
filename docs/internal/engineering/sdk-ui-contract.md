# SDK UI contract

Agreed 2026-11-24. This document records the responsibility boundaries for SDK v2
UI migration. It is an architectural agreement, not a claim that the viewers or
notebook tools have already been migrated.

## Reproducibility of permanent network changes

All permanent changes to the network must be reproducible from the project's
documented, user-editable source files alone. This rule applies to every
planner and authoring method, including manual edits, SDK calls, panels,
notebooks and automated recommendations.

The server may calculate proposals and maintain temporary planning state.
A change becomes permanent when the accepted configuration is recorded in
the source files. The SDK may help users review and save changes explicitly.
A generated file may become a source file through explicit adoption as a
documented project input. The compiler must never implicitly apply an override
merely because a previous operation left a file in the output directory.

To verify reproducibility, copy only the source files into a clean workspace,
synchronize them to a fresh server project and compile with the same compiler
version. The resulting network configuration must include every accepted
permanent change without replaying decisions or requiring a previous compiled
scenario, checkpoint, operation journal, kernel state or generated outputs.
This requirement concerns the network configuration. Cached computations and
historical reports may be persisted separately.

A working configuration may additionally use temporary layers defined by a
project contract. The [ordered antenna placement layers](../../../project-contracts/antenna-placements.toml.md#ordered-working-layers)
are one such case. The SDK synchronizes their explicit inventory separately
from permanent sources. The server resolves the selected layers. Removing
all layers restores the baseline on recompilation. Only explicit consolidation
promotes working changes into editable inputs, with backups managed by the SDK.
This rule takes precedence over earlier single-override and export behavior.

## Antenna orientation

Server callers (Graph, Mesh or Cell) select the specialized algorithm, resolve
eligible interfaces and neighbors, and convert topology, model parameters and
terrain data into physical inputs. They translate results back to placements
and evaluate network effects. Keep routing policy, IDs, file formats and
model lookup outside orientation algorithms.

AntennaPlanner orientation methods accept coordinates, heights, angles and
numerical constraints as needed. Each method solves one geometric problem.
Avoid dispatch by antenna model. Directional pointing takes one source and
one target. Batch selection and iteration belong to the caller. Radiation
pattern evaluation may separately use the antenna library.

### Sector rotation

`AntennaPlanner.suggest_sector_orientation` searches a common azimuth offset
for tunable sectors at one origin. The caller supplies bearings, initial axes,
beamwidths, optional tuning flags, sector-by-target eligibility and
optional nonnegative load per target. Cell supplies interface compatibility,
uses unit loads and maps the resulting rotation back to the site.

Each target contributes once to overall coverage and to every eligible sector
covering it. The score combines the uncovered fraction and the population
standard deviation of sector loads divided by their mean. The result reports
the starting and selected orientations with covered target indices per sector.
An overlapping target is a candidate for multiple sectors. Exclusive traffic
assignment and routing remain caller decisions.

## Server and client responsibilities

The server is independent of the UI. It owns project interpretation, validation,
compilation, planning and domain processing. Its public API and documented files
must support Python scripts, notebooks, custom applications and AI agents.

The core Python SDK encapsulates API access and local file IO: project lifecycle,
input synchronization, operation polling, artifact delivery and local persistence.
It must not require UI code to perform these operations.

## Explicit imports and dependencies

UI code belongs in separate modules from the core client. Jupyter tools require
a separate, explicit import. Importing the core SDK must neither load notebook
modules nor require Jupyter dependencies. Notebook dependencies must be optional
installation dependencies.

HTML/JavaScript viewers must remain usable outside Jupyter. Notebook display
adapters and interactive notebook controls are separate from HTML generation.
Exact module names and exported classes will be settled during migration; this
contract does not introduce new SDK entry points.

The [advanced Mesh operations contract](../../../project-contracts/mesh-operations.md)
defines the public calls/artifacts implemented in steps 5.2–5.3. Its three tools are a
latest-network viewer, expansion/retry controls and a link-redesign panel.
Proposal inspection reuses viewer functionality; no historical-round browser
is required. Debugging uses a batch of one round.

## Three UI roles

| Role | Inputs | Behavior and outputs |
| --- | --- | --- |
| A — Visualization | Locally saved artifacts | Display existing data or export HTML without requiring a server connection. |
| B — API controls | User choices and, where useful, local artifacts | Invoke public SDK/API operations, including existing conveniences such as retrieving feature profiles while browsing links. |
| C — Input authoring | Local artifacts and user edits or selections | Save documented local input artifacts for synchronization and subsequent API calls. |

B is an optional convenience rather than a prerequisite for the architecture.
Retain useful existing live retrieval behavior deliberately. Browsing or scrolling
must not implicitly launch planning or modify the project.

These roles describe behavior, not presentation technology. A tool can combine
roles, and Jupyter integration does not determine its role. Any server-dependent
action must be explicit; a visualization of saved data must remain distinguishable
from a live retrieval or planning action.

## Artifact ownership and transfer

The UI consumes locally saved server artifacts. Server-generated results,
features and checkpoints arrive through the SDK's automatic operation output
delivery; the UI must not create a parallel output synchronization mechanism.

UI-authored configurations, selections and other inputs are saved locally in
documented formats, then explicitly synchronized as inputs before the operations
that consume them. The server validates their meaning and applies them. Local
formatting or interaction checks do not replace authoritative server validation.
Do not silently overwrite source inputs with server output or viewer exports.

Exported HTML is normally a local presentation artifact, not a project input to
upload. A new artifact intended for a later API call must have a public file
contract and a defined place in the input transfer workflow.

## Every workflow is available without the UI

Users and agents must be able to reproduce every workflow by calling the public
API and creating or editing documented files directly:

- A viewers consume artifacts that other tools can also read.
- B controls use public operations available independently of the control.
- C tools produce files that users can prepare without the tool.

No hidden domain processing, private UI-only endpoint or UI-only state may be
required to continue a project. Temporary display state can stay in the UI, but
any decision needed by a subsequent operation must be expressed in its public
request or a documented input artifact. Notebook controls call the same public
SDK methods available to ordinary Python clients.

## User-facing notebook requirements

Keep visible Python to the minimum needed for the task. Use Markdown for
instructions, expected results, and decisions. Code cells should contain only
essential imports, user settings, and SDK, viewer, or control calls. Keep
setup plumbing, widget callbacks, and error handling in the SDK's Jupyter
integration. The terminal workspace script handles installation. A notebook
can show the installed SDK version.

New examples use a normal project-opening cell followed by a panel cell.
Notebook variants reuse the same project identity, inputs and saved outputs.
Keep remaining workflow actions in the panel with revisitable output tabs and
collapsed explanations of equivalent SDK commands and arguments. Panels own
and recreate their viewers rather than relying on another cell's display.

Show a compact run summary with the last successful action, submitted arguments,
UTC timestamp and freshness of displayed results. Preserve this record after a
failed action. Mark dependent results outdated after upstream changes; identify
partial results and results retrieved from saved state. Do not infer historical
computation arguments from current controls. Tab navigation and changing settings
must not run planning. This is the model for new examples, not an instruction to
migrate every existing notebook automatically.

SDK failures in notebook cells and controls must show a short, plain-language
message by default. Explain what failed and how to proceed when a recovery
action is known. Keep raw Python exceptions and tracebacks out of normal
output. Show diagnostic details only in explicit debug mode. Python callers
can still handle SDK exceptions and structured operation reports directly.

Before publishing a user example, review its visible code and verify that an
SDK failure produces a readable message in the intended notebook kernel.

## Migration review criteria

Mesh controls retain local settings and expose `change_config(**values)` for
notebook/script updates without rebuilding controls. Changes affect the next
request; they do not start planning or change a running request/pending proposal.
The server owns accepted state and the pending-decision barrier. An applied
redesign is delivered as the new current network before the controls refresh.

Before migrating each existing viewer or panel:

1. Identify its A/B/C behavior, including live retrieval and Python callbacks.
2. Identify the local input/output artifacts and the public operations it uses.
3. Ensure the workflow can be performed without the viewer or notebook kernel.
4. Keep rendering and file authoring on the client; retain domain decisions and
   authoritative validation on the server.
5. Verify that core imports do not pull in Jupyter, saved HTML works outside a
   notebook, and UI-produced inputs can also be prepared manually.

The [SDK migration plan](sdk-refactoring-plan.md) tracks implementation scope.
The [module inventory and TODO list](network-service-module-inventory.md) tracks
remaining work. Public file/API specifications belong in
[project contracts](../../../project-contracts/README.md); this document defines
internal ownership and migration rules.

## Implemented presentation import (step 5.4)

`from cisei_planning_sdk_v2.ui import NetworkView, ProposalView` is the explicit
read-only HTML layer. Core imports do not load it. The implementation supplies
portable HTML generation, project artifact loaders and an HTML representation
protocol without importing notebook packages. Optional Jupyter controls remain
step 5.5; no notebook module is provided by this increment. Public usage and
layout boundaries are in [local viewers](../../../project-contracts/local-viewers.md).
Browser/notebook visual acceptance remains pending.

User reaffirmed after the toolbar prototype: exported HTML remains strictly a
viewer. Remove the replanning container and keep only display/navigation tools.
The records table is hideable and initially hidden, with freed height assigned
to the canvas. Link-replanning controls may belong to the separately imported
Jupyter layer; their design remains deferred for later discussion.
