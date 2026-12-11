# Verification scope

Verified on 2026-12-03 against Network source commit `8a65ccb` and the reviewed
local documentation updates identified by SHA-256 in `provenance.json`.

## Completed checks

- Parsed the portable manifest and skill YAML frontmatter; the bundled
  skill-creator validator reports `Skill is valid!`.
- Verified the ZIP has one plugin root, exact inventory, valid CRCs and matching
  sizes/SHA-256 for every inventoried file. Checked local Markdown file links
  remain inside the package and resolve to included resources.
- Parsed the authored Python workflow examples. No private session files,
  output-delivery databases, real site inventories, symlinks or service secrets
  are bundled.
- Extracted the ZIP into a temporary folder and validated/compiled the LTE,
  Wi-SUN and hybrid phase-1/phase-2 inputs with the actual server compiler.
- Calculated metrics and solved with the actual Cell/Graph engines using
  deterministic synthetic values (`fspl=90`, `delta_diffra=0`, `dist_m=1000`).
- LTE: two candidates; the deliberately distant third client remains outside
  the 2000 m candidate cap.
- Wi-SUN: three candidates; all four fictional sites obtain finite ranks.
- Hybrid: two phase-1 candidates; three equipment replacements; seven phase-2
  candidates; all four sites obtain finite ranks. The original tower remains
  the sole initial connected site and the source study is unchanged.

## Limits

These are technical input/workflow checks, not measured coverage, capacity,
interference or real geographic-data validation. No live Features extraction
was requested. Plugin installation, host discovery and real user interaction
have not been tested across target applications. The ZIP is an export, not an
installed plugin, deployed server or public-directory submission.

## Rebuild from the Network checkout

```sh
python3 scripts/build-project-assistant.py
python scripts/validate-project-assistant.py release/cisei-project-assistant-0.1.0.zip
```

The builder uses the standard library and emits the ZIP and `.sha256` file
under `release/`. The verifier needs the Network development dependencies and
SDK v2 source; it only modifies temporary extracted studies. Rebuilding refreshes
the copied current documentation, metric assets and provenance. Review source
changes and update this verification record when behavior changes.
