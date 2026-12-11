# Troubleshooting by stage

| Symptom | Check and action |
| --- | --- |
| Files written but project not validated | Sync raw sources, then call server validation. Writing TOML is not a completed build. |
| Unknown profile/interface/antenna | Check spelling and hierarchy; use profile IDs in inputs, concrete interface IDs in placements/edges. Never expose generated `__placement_*` IDs as user-selected profiles. |
| External antenna YAML listed under `[files]` fails | Embed model definitions in `antenna_library`; the compiler has no `antenna_library` file role. Legacy upload calls are not v2 methods. |
| Link costs incomplete | Inspect metric `valid`, `issues`, `complete`, progress and Features reachability. It can be extraction failure or unfinished batching; it does not prove the service is absent. |
| Terrain route unavailable | Verify the updated Features worker handles `POST /terrain_propagation`. A responding hub OpenAPI route alone does not establish that. No automatic fallback occurs. |
| Metric needs missing descriptors | Choose full extraction or a metric explicitly compatible with terrain. Absent fields are not calculated zeros. |
| Old/incomplete raw values reused | Choose an appropriate new `feature_cache_name`, start at offset zero and recompute complete costs before solving. Keep older namespaces for reproducibility. |
| Group/name switch rejected | Restart metric batching at `batch_offset=0`; do not combine partial batches from different choices. |
| Local artifacts missing after a successful computation | Recover the pending operation ID. Do not repeat extraction/solve to repair delivery. |
| Kernel variable missing, but study exists on disk | Reopen the project and use saved artifacts/path-based helpers. Do not rerun all prior phases just to recreate a Python variable. |
| Tuning changed nothing | Check `auto_tune` on selected profiles, preview versus apply, and whether the search found a better geometric score. Fixed profiles never rotate automatically. |
| Old candidate/solution view | Inspect current SDK report and effective placements; rebuild the owned view. Another notebook's widgets do not update automatically. |
| `VBox(...)` text instead of panel | Install SDK Jupyter extras into the kernel environment and enable the frontend's widgets support. |
| Current code absent from a notebook kernel | Editable source changes may still require reloading modules/restarting the kernel. Dependencies and widgets also need the correct kernel environment. |
| Another active project | Inspect status and explicitly close the intended prior project before activating another; do not silently terminate it. |
| Prepared phase-2 inputs differ | Review recipe/source changes; choose a new destination or deliberate reapply with backups. Do not overwrite a finished study to refresh a display. |

Use structured `issues` and filenames/fields to explain a failure in normal
language. Notebook feedback hides SDK stack traces by default; the diagnostic
environment switch is `CISEI_NOTEBOOK_DEBUG=1`. Core Python APIs still raise
exceptions where documented. Never publish tokens or `.session.json` for support.

Inside a container, `localhost` means that container. Use a Features address
reachable from the network worker and a Network address reachable from the SDK
host. A running Docker process is not proof that all extraction endpoints or
geographic datasets work. Test the requested operation, not just a port.
