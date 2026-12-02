# Hybrid study — phase 1

Pure LTE inputs for [example 3](../../notebooks/v2_example_3_lte_hybrid.ipynb).
This is an independent baseline using the reviewed example 2 inputs. Its saved
compilation, feature batches and LTE solution are included. The portable
`restore-inventory.json` records their sizes, SHA-256 hashes and provenance so
`open_source_example` can restore a fresh checkout without the private `.outputs/`
delivery database or session credentials. Local completed delivery records take
precedence after the project has been used.

Keep the scenario and node CSV in LF format: their exact bytes identify the saved
compilation. Explicit restoration rejects edited or missing snapshot artifacts.
When opening the source example, unavailable saved outputs instead trigger a
fresh build from the scenario and nodes. Previous generated files are preserved
under `.outputs/rebuild-backups/`; stale solution files are removed from the
active project folder. Candidate, metric and solve cells then run normally.
Close phase 1 before opening phase 2. Building candidates or computing metrics
again follows the notebook's normal execution path and invalidates saved later
stages as documented in the notebook.
