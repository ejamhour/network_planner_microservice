# CISEI Project Assistant

A knowledge-and-skills plugin for engineers creating CISEI SDK v2 projects.
It contains one project-creation skill, practical guidance, selected current
contracts, SDK documentation and three small synthetic starter studies.
This package is separate from the older CISEI engineering-design plugin.

## Use

Import the ZIP into a host supporting Agent Plugins 1.0 packages. The portable
manifest is `plugin.json`; the skill is discovered under `skills/`.
Host-specific ZIP import and installation support varies. This export has not
been installed or exercised in every host, and contains no account registration.

For an agent without plugin import, extract it and explicitly provide
`skills/cisei-create-project/SKILL.md` and its referenced files. That supplies
the same guidance but does not install tools. Example request:

> Help me create a CISEI project from this CSV. Towers provide LTE access;
> some sites may need Wi-SUN relaying. Inspect my inputs, identify the missing
> engineering choices and prepare reviewable SDK v2 project files.

## Capabilities and environment

The skill guides requirement gathering, planner selection, input authoring,
validation, feature/metric selection, execution and interpretation. Templates
use fictional site IDs/positions and explicitly assumed RF budgets.

Creating files requires the host's file-writing capability. Executing the
projects additionally requires Python, `cisei-planning-sdk-v2`, a reachable
Network service and, for real RF extraction, an updated Features service.
Notebook UI is optional and needs SDK Jupyter extras and widget support.
Service URLs are supplied by the user/environment; the package has no fixed
deployment, embedded credentials, MCP server, or automatic service launcher.
Without execution tools, the agent can prepare files and explain commands;
it must label compilation/calculation as unverified.

## Contents and versions

- `skills/cisei-create-project/SKILL.md`: agent entrypoint and routing.
- `references/`: user-oriented guidance, contracts and SDK snapshot beneath
  that skill. Read the topic needed for the current task.
- `assets/templates/`: `lte`, `wisun` and `hybrid` source inputs beneath the skill.
- `provenance.json`: source commits, actual documentation hashes, package file
  hashes and snapshot date. SDK version alone is insufficient to identify this
  implementation; the source currently reports SDK v2 `0.1.0`.
- `VALIDATION.md`: verification scope and limits.

Source/document snapshots can include reviewed local changes not yet committed.
The provenance records that explicitly. When a connected installation differs,
use its actual supported API and refresh the snapshot rather than inventing
compatibility. Historical internal engineering proposals are not included.

This is a private export for review/use, not a public-directory submission.
