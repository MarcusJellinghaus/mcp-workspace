# Step 3 — CI change detection: run listing and markers

## LLM prompt
Read `pr_info/steps/summary.md` (sections "Snapshot gains an optional `runs` key" and
"Fingerprints") and this file. Add the repo-wide workflow-run listing (2 raw requests per
snapshot, lazy), store run markers in the snapshot, and add the head SHA's marker to the `ci` and
`alerts` fingerprints. Tests first, then implementation. Run format, mypy, ruff, pytest; commit as
one commit.

## WHERE
- modified: `src/mcp_workspace/github_operations/caching/_pr_fetch.py`
- modified: `src/mcp_workspace/github_operations/caching/pull_requests.py`
- modified: `tests/github_operations/caching/_pr_cache_test_helpers.py`
- modified: `tests/github_operations/caching/test_pull_requests_results.py`,
  `tests/github_operations/caching/test_pull_requests_alerts.py` (steady-state counts)
- new: `tests/github_operations/caching/test_pull_requests_run_markers.py`
- new: `tests/github_operations/caching/test_pull_requests_mcp_coder_compat.py`

## WHAT
`_pr_fetch.py`:
```python
_RUNS_PARAMS: dict[str, Any] = {"per_page": 100, "exclude_pull_requests": "true"}

def _fetch_run_markers(repo: Repository) -> dict[str, dict[str, str]]:
    """Return {"by_sha": {...}, "by_branch": {...}}: max run updated_at (raw ISO) per head SHA / branch.

    Lists the newest page plus the in-progress runs. Undecorated: errors propagate."""
```
`_valid_snapshot`: after building the 3-key dict, add `runs` only when
`isinstance(runs, dict)` and both `runs.get("by_sha")` and `runs.get("by_branch")` are dicts:
`snapshot["runs"] = {"by_sha": ..., "by_branch": ...}`. Otherwise omit the key.

`pull_requests.py`:
```python
def _run_markers(self) -> dict[str, dict[str, str]]   # lazy, like _base_tip
def _ci_fp(self, pr: OpenPullRequest, issue: IssueData | None) -> list[Any]
    # [_fp_root(pr, issue), pr["head_sha"], self._run_markers()["by_sha"].get(pr["head_sha"])]
```
- `_ci_status` and `_alerts` use `fp = self._ci_fp(pr, issue)` (identical fp for both; `_alerts`
  keeps checking `self._cached(pr, "ci", fp)` with it).
- `_merged_snapshot` tie branch:
  `merged = {**disk, "base_tips": tips}`; if `"runs" not in disk and "runs" in mine`:
  `merged["runs"] = mine["runs"]`.

## HOW
- Request: `repo.requester.requestJsonAndCheck("GET", f"{repo.url}/actions/runs", parameters=...)`
  — only `requestJsonAndCheck` on the requester; never `head_sha=`; never `get_workflow_runs`.
- `_run_markers` calls `self._snapshot_or_fetch()` first (so `ci_status` / `alerts` now always need
  a snapshot), sets `snapshot["runs"]` and `self._snapshot_dirty = True` when the key is missing.
- Errors propagate unstored; rate limits are turned into `GitHubRateLimitError` by the existing
  `_guarded` around `ci_status` / `alerts` (save becomes a no-op).
- `find_pr` / `open_prs` / `base_tip` / `mergeable_state` / `feedback` / `label_events` never list runs.

## ALGORITHM
```
markers = {"by_sha": {}, "by_branch": {}}
for extra in ({}, {"status": "in_progress"}):
    _, data = requester.requestJsonAndCheck("GET", url, parameters={**_RUNS_PARAMS, **extra})
    for run in data.get("workflow_runs") or []:
        at = run.get("updated_at"); skip unless str
        for key, field in (("by_sha", "head_sha"), ("by_branch", "head_branch")):
            name = run.get(field); if str and at > markers[key].get(name, ""): markers[key][name] = at
return markers
```

## Test helpers (`_pr_cache_test_helpers.py`)
- `_RUN_UPDATED = "2026-10-27T09:05:00Z"`.
- `_run(status="completed", conclusion="success", *, updated_at=_RUN_UPDATED, head_sha="sha5",
  head_branch="5-x")` — sets these attributes (strings) on the Mock.
- `_Env.__init__`: `self.repo.url = "https://api.github.com/repos/o/r"`;
  `self.repo.requester.requestJsonAndCheck.side_effect = self._list_runs`.
- `_Env._list_runs(verb, url, parameters=None, **_kw)` builds the payload from `self.runs` at call
  time (one source of truth): filter by `parameters.get("status")` if present; return
  `({}, {"total_count": n, "workflow_runs": [{"id", "head_sha", "head_branch", "status",
  "updated_at"} ...]})`.
- Existing `get_workflow_runs` counts stay valid (the listing doesn't use it). Only:
  - `test_pull_requests_results.py::TestSteadyState`: `len(env.repo.method_calls) == 2` → `4`
    (plus `env.repo.requester.requestJsonAndCheck.call_count == 2`); rename/docstring accordingly.
  - `test_pull_requests_alerts.py::TestSteadyState`: `len(env.repo.method_calls) == 1` → `3`
    (same extra assertion).

## TDD — tests first (`test_pull_requests_run_markers.py`)
- `_fetch_run_markers` unit (Mock requester): exactly two calls with url `.../actions/runs`,
  parameters `{"per_page": 100, "exclude_pull_requests": "true"}` and the same plus
  `"status": "in_progress"`; no `head_sha` key; max `updated_at` per SHA and per branch across both
  responses; runs missing `updated_at` / `head_sha` are skipped; values are `str`.
- Error from the requester propagates (`GithubException` 500).
- Acceptance re-run: `env.runs = [_run("completed", "failure")]`, `ci_status` stores failure;
  `env.runs = [_run(updated_at="2026-10-27T09:30:00Z")]`; `_age_snapshot()`; next run returns
  `success` without bypass.
- Same `updated_at` after `_age_snapshot()` → stored result served (`get_workflow_runs` count 1).
- Within the duplicate-protection window a changed run is not seen (marker reused from snapshot).
- Head not in listing (listing returns other SHAs) → stored fp ends with `None`; second run hits.
- `ci` and `alerts` stored fps are equal and have 3 elements (alerts fetcher patched).
- `find_pr` + `open_prs` only → `requestJsonAndCheck` not called; saved snapshot has no `runs`.
- Two PRs' `ci_status` in one run → 2 listing requests total; next run within window → 0.
- Loaded snapshot without `runs` within the window → listed once, saved with `runs`, `fetched_at`
  unchanged.
- Malformed `runs` on disk (e.g. `[]`, `{"by_sha": []}`) → dropped, re-listed.
- Tie merge: two caches load the same disk snapshot; one lists runs (via `ci_status`), the other only
  `base_tip("develop")`; saving both keeps `runs` and both tips. Disk `runs` wins over mine on a tie.
- Rate limit from the listing → `GitHubRateLimitError`, `save()` writes nothing.

## TDD — `test_pull_requests_mcp_coder_compat.py`
Mirror mcp_coder's `tests/workflows/pr_health/test_checks_warm_cache.py` fake (read it via the
`mcp_coder` reference project): `MagicMock` requester with `per_page = 30`, `is_not_lazy = False`,
`requestJsonAndCheck` side effect that filters a table of full run payloads by `head_sha` /
`status` / `branch` params; `repo.url` string; `repo.requester = requester`;
`repo.get_workflow_runs.side_effect` builds a real `PaginatedList(WorkflowRun, requester, ...)`.
Test: warm pass (`ci_status` + `alerts` for 3 PRs), age the snapshot, second pass →
0 `get_workflow_runs` calls with `head_sha` in kwargs, alerts fetcher not called, and every
requester call's URL contains `actions/runs`.

## DATA
Snapshot `runs`: `{"by_sha": dict[str, str], "by_branch": dict[str, str]}`.
`ci` / `alerts` fp: `[root, head_sha, marker | None]`.

## Checks
`run_format_code`; `run_mypy_check`; `run_ruff_check`; pytest on
`tests/github_operations/caching`, then the unit suite; `check_file_size` on
`pull_requests.py` (≤ 750). Commit: `feat(caching): detect CI changes with a repo-wide run listing`.
