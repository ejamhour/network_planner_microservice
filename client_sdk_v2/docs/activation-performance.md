# Activation profiling

Enable `configure_context(debug=True)` before opening. The notebook opening
helper then prints a server-side activation breakdown after activation returns.
The ten-second opening heartbeat continues while awaiting that response.
Programmatically use `project.activate(debug=True)`; the response's optional
`activation_timings` and local `project.activation_timings` contain total elapsed
seconds plus stages (`stage`, `depth`, `calls`, `elapsed_seconds`). Explicit
`debug=False` overrides context defaults. Without debug, timing details are not
returned or printed. No timings are stored in planning checkpoints.

The service accepts the optional `?debug=true` query on project activation.
Measurements are request-local and propagate through the activation thread pool.
Repeated phases at the same nesting path are aggregated. Child durations are
included in their parent; do not add all rows together. Server timing excludes
HTTP transport and dependency authorization before route entry; client opening
timing covers the whole activation request. Profiling does not change integrity
checks, cache semantics, failed-study history, or run any planning/Features work.

## Measured e06 saved project, 10 December 2026

A real saved-project opening on this computer measured 40.663 s inside activation:

| Activation phase | Seconds |
| --- | ---: |
| Reconcile interrupted operations | 8.088 |
| Load compiled project | 0.002 |
| Restore Features cache | 16.449 |
| Restore planning checkpoint | 16.122 |

Features restoration spent 15.868 s resolving published file versions, 0.018 s
hashing chunk bytes, 0.131 s parsing chunk JSON, and 0.416 s validating/indexing
feature records. These nested measurements explain most of the Features phase.

Planning restoration included reading the Mesh preparation report twice (2.959 s)
and Mesh reconstruction (12.661 s). The latter comprised pole inventory loading
(2.278 s), planner/pole initialization (3.403 s), and expanded-network loading
(6.970 s). Initial graph reconstruction was 0.092 s.

A focused journal-only follow-up measured 7.630 s for reconciliation. Its query
and locking were negligible; 16 reservations still marked running already had
published completion responses. Reading their status deserializes 468.0 MiB of
response JSON. For three sampled Features chunk lookups, publication-response
JSON parsing took 1.134 s, SQLite response retrieval 0.109 s, while parsing the
actual chunk JSON took 0.005 s. All 29 chunks refer to 13 publications; the current
lookup path reparses 952.1 MiB of response JSON across those lookups. The largest
individual response is 81.3 MiB. These numbers are evidence from this saved study,
not performance guarantees or an estimate of raw cache size.

Relevant code: `OperationExecution.reconcile_background()` calls `status()` even
for published reservations; `status()` reads/parses their full saved responses.
`OperationOutputs.download()` calls `recover()` to obtain a file descriptor;
`recover()` reads/parses the full publication response for every lookup. Large
responses contain planning reports, not only the small file manifests needed.

Targets identified by the initial profile (the first two are now implemented below):

- Exclude already published operations when reconciling unfinished jobs.
- Resolve file descriptors without repeatedly deserializing complete result reports.
- Avoid duplicate Mesh-report parsing and profile copies in expanded-state restoration.

The profiling worker was released after measurement. Project files, accepted
network and cached Features were retained. No repeater search or Features request
was executed. The original reported 36.8 s and this 40.7 s observation are separate
runs; timings vary with load, filesystem cache and memory pressure.

## Indexed descriptors and reconciliation optimization

Implemented after the initial profile:

- Each publication atomically stores its small inventory in
  `publication_manifests` and file descriptors in `publication_files`, indexed by
  operation/path and by path/hash/sequence. Dependency validation and download
  resolve exact descriptors without deserializing full operation reports.
- Internal inventory-only consumers use `checkpoint_manifest()`. Existing
  `checkpoint()` and `recover()` retain their full-response behavior.
- Old publications are backfilled on demand from SQLite's `$.outputs` extraction,
  once per publication. File-version searches also backfill missing legacy
  entries before choosing the latest matching path/hash. The original journal,
  operation responses, file contents and integrity checks are retained.
- Reconciliation selects only unpublished running Mesh reservations. Published
  results already establish completion; genuinely unfinished jobs still follow
  the existing status/lease recovery path.

The same e06 saved project was opened twice with profiling, without construction
or Features calls:

| Phase | Before | First indexed open | Indexed reopen |
| --- | ---: | ---: | ---: |
| Reconcile operations | 8.088 s | 0.002 s | 0.001 s |
| Load compiled project | 0.002 s | 0.004 s | 0.002 s |
| Restore Features cache | 16.449 s | 2.401 s | 0.715 s |
| Restore planning checkpoint | 16.122 s | 16.387 s | 17.270 s |
| **Server activation total** | **40.663 s** | **18.796 s** | **17.990 s** |
| Saved-project opening total | 68.9 s | 22.6 s | 22.1 s |

The first indexed open includes activation-time legacy backfilling. Some current
checkpoint inventories are backfilled by the preceding availability checks.
Activation dropped about 56% in the indexed reopen. Remaining time is dominated
by Mesh reconstruction and saved-report parsing; those were not optimized.
All profiling workers were released and project storage retained. These are
observed runs on this computer, not benchmark guarantees. Current Features JSON
chunks/index format and failed-study history are unchanged.
