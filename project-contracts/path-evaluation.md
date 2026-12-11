# Saved preferred-path and network evaluation (SDK v2)

Implemented for Graph, Cell and Mesh; this is evaluation, not parent optimization.

```python
report = project.mesh.evaluate_paths(
    path_metric="max_load_weighted_path", network_metric="default_network",
)
```

`graph.evaluate_paths` and `cell.evaluate_paths` use the same protocol within their
own namespaces. `POST /projects/{project_id}/{planner}/solution/evaluate-paths`
requires an active matching solved planner and synchronized inputs. JSON accepts
only `path_metric` and `network_metric`; defaults are as shown. References are
simple server metric resource names or inline metric specifications, not arbitrary
file paths. Formula compilation uses the existing metric compiler.

The SDK makes a normal durable project operation and saves its announced output
inventory. The server uses `GraphPlanner.score_paths` and `network_metric`, with
the attached-equipment inventory loaded from project inputs. It does not call
Features, search for repeaters, recompute link metrics, change parents or rerun
RPL. It preserves the solution's execution parameter hash and topology.

Traffic weights are nonnegative `attached_equipment.traffic_units`; blank values
count as 1. The scorer aggregates weights by device/application and propagates
them along the saved preferred tree. It scores one served endpoint interface per
attached device (the lowest-rank interface), not each attached item as a separate
path. Secondary parent alternatives do not receive those preferred-route loads.
When no attached inventory exists, normal planner endpoint scoring is used.
An empty scored set fails with a structured issue, not a fictitious zero score.

`max_load_weighted_path` is the maximum aggregate load times link cost along the
path. `default_path` sums link costs. `default_network` averages scalar path
scores; resource metrics requiring separate link-level context are not provided
that context by this scalar-network evaluator. In particular, E06-02's distinct
congested-link optimization is not implemented by this method.

Successful response fields include `valid`, `stage`, `issues`, project/input
identity, `parameter_hash`, `path_metric`, `paths` (origin/device/segments/score)
and `network_evaluation`. The latter contains `path_metric`, `network_metric`,
`path_scores` mapping, `network_score` and `summary` with path count, average,
worst origin/score and inclusive P50/P90/P95. For one scored path, all percentiles
equal that score. Unserved origins do not enter the average; connectivity must
be assessed separately. These scores are not physical throughput or capacity.

`result.json` receives `path_metric`, `path_scores`, `path_details`,
`path_origins` and `network_evaluation`. Durable publication includes the updated
result and planning checkpoint. Invalid specifications do not overwrite the
previous result. Reopening retrieves these saved evaluation fields without a
new computation. Changed topology, link costs or traffic inputs require a new
matching solution and evaluation; rerun evaluation after pruning or replanning.

`PathEvaluationView(report_or_result_path)` is a read-only HTML report in
`cisei_planning_sdk_v2.ui`. It shows metric names, network score, percentiles and
per-origin scores. It performs no calculation or API calls. It requires saved
`network_evaluation` evidence; missing evidence is not fabricated.

E06-01 uses this evaluation after pruning and leaves parent optimization for a
separate phase. The original 39-item traffic inventory is synthetic, not measured.

### Readiness and reopening

Worker project status exposes `{planner}.evaluate_paths`, using the same solved
execution prerequisites as the evaluation endpoint. A valid solved checkpoint
restores evaluation readiness without generating candidates or computing metrics
again. A checkpoint at the `mesh_repeaters` boundary does not restore final
candidate/execution state, even if an older `result.json` remains locally.
Notebook panels must derive planning-button availability from worker status,
not the mere presence of local result files. A kernel restart alone does not
invalidate a valid solved checkpoint.
