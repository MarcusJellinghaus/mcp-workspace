# Step 4 — Cached branch CI

## LLM prompt
Read `pr_info/steps/summary.md` (section "Branch CI in its own top-level section") and this file.
Add `PullRequestCache.branch_ci_status(branch)`, stored in a new top-level cache section
`branch_ci` keyed by branch, with the branch's run marker as fingerprint and its own merge in
`save()`. Tests first, then implementation. Run format, mypy, ruff, pytest; commit as one commit.

## Precondition
If `PullRequestCache._run_markers` (step 3) does not exist, write one line to
`pr_info/.blocked.txt` and stop.

## WHERE
- modified: `src/mcp_workspace/github_operations/caching/_pr_fetch.py`
- modified: `src/mcp_workspace/github_operations/caching/pull_requests.py`
- new: `tests/github_operations/caching/test_pull_requests_branch_ci.py`
- modified: `tests/github_operations/caching/test_pull_requests_mcp_coder_compat.py` (one test,
  one table row)

## WHAT
`_pr_fetch.py` — generalise, keeping the positional order:
```python
def _fetch_ci_status(repo: Repository, head_sha: str | None, branch: str) -> tuple[CIStatusData, bool]
```
- `head_sha` given → `repo.get_workflow_runs(head_sha=head_sha)[:25]` (unchanged).
- `head_sha is None` → `filter_runs_by_head_sha(list(repo.get_workflow_runs(branch=branch)[:25]))`
  (`# type: ignore[arg-type]` as in `ci_results_manager`); `commit_sha` = `runs[0].head_sha`.
- Rest unchanged: no runs → `({run: {}, jobs: []}, False)`; never `run.jobs()`.

`_pr_fetch.py` — new validator:
```python
def _valid_branch_ci(value: Any) -> dict[str, dict[str, Any]]:
    """Return the branch-CI entries that are well-shaped: str branch -> entry dict."""
```

`pull_requests.py`:
```python
def _hit(entry: Any, fp: list[Any], now: datetime) -> bool:
    """True for an unexpired entry dict with matching fp."""   # module-level; used by _cached too

def branch_ci_status(self, branch: str) -> CIStatusData:
    """Return the aggregate CI status of the branch's newest commit (no PR needed), without jobs.
    Stored when final or "no runs"; fingerprint = the branch's run marker. Raises
    GitHubRateLimitError (save() then a no-op); other errors propagate."""
    return self._guarded(self._branch_ci_status, branch)

def _cached_branch_ci(self, branch: str, fp: list[Any]) -> tuple[bool, Any]
def _store_branch_ci(self, branch: str, fp: list[Any], value: CIStatusData) -> None
```
- `__init__`: `self._loaded_branch_ci = _valid_branch_ci(data.get("branch_ci"))` — not filtered by
  `bypass_prs` (PR numbers only); `self._fetched_branch_ci: dict[str, dict[str, Any]] = {}`.
- `_cached` keeps its PR signature; its entry check becomes `_hit(entry, fp, now)`.
- `_store_branch_ci` writes `{"fp", "value", "expires_at": new_expiry(utc_now(), MAX_AGE)}` into
  `self._fetched_branch_ci[branch]`.
- `save()`:
  - no-op check: `self._snapshot_dirty or self._fetched_results or self._fetched_branch_ci or self._bypass`;
  - inside `_merge_and_save`, after the results merge:
    ```python
    branch_ci = {b: e for b, e in _valid_branch_ci(disk.get("branch_ci")).items()
                 if not is_expired(e, now)}
    branch_ci.update(self._fetched_branch_ci)
    ```
    and write `"branch_ci": branch_ci` next to `"results"`. Not pruned to snapshot PRs, not touched
    by `bypass_prs` (comment: branch entries have no PR; expiry-only pruning).
  - `results` pruning (`k in snapshot["prs"]`) is unchanged.

## HOW
- `_guarded` wraps the call (rate limit → `GitHubRateLimitError`, `_rate_limited = True`).
- `_run_markers()` calls `_snapshot_or_fetch()`, so a branch-only run always has a snapshot to save.
- `get_latest_ci_status` in `ci_results_manager.py` is not touched.

## ALGORITHM
```
fp = [self._run_markers()["by_branch"].get(branch)]
hit, value = self._cached_branch_ci(branch, fp); if hit: return value
status, final = _fetch_ci_status(self._repository(), None, branch)
if final or not status["run"]: self._store_branch_ci(branch, fp, status)
return status
```
`_cached_branch_ci`: check `self._fetched_branch_ci.get(branch)` then
`self._loaded_branch_ci.get(branch)` with `_hit`; return `(True, entry["value"])` on the first hit.

## TDD — tests first (`test_pull_requests_branch_ci.py`, using `_Env`)
- Final result stored under top-level `_read()["branch_ci"]["5-x"]` (not in `results`); next run
  (snapshot within window, and after `_age_snapshot()` with unchanged `updated_at`) → no new
  `get_workflow_runs` call.
- "No runs" (`env.runs = []`) stored and reused.
- Not final (`in_progress`, `queued`; and failure + in_progress) → not stored, fetched each run.
- Marker change (`updated_at` changed, `_age_snapshot()`) → fetched again.
- `get_workflow_runs` called with `branch="5-x"` only (no `head_sha`); `run.jobs` never called
  (helper's `_run()` already raises on `jobs()`).
- Newest-SHA filter: runs on two SHAs → `run_ids` / `commit_sha` of the first run's SHA only.
- Branch-only run (no `find_pr`) → file has a snapshot and `branch_ci["5-x"]`.
- Save no-op check: loaded snapshot within the window that already has `runs` (snapshot not dirty),
  `branch_ci_status` fetches a final result → `save()` writes the `branch_ci` entry.
- Own merge: a disk `branch_ci` entry for another branch is kept when this run saves its own; a PR-only
  run (`ci_status` only) keeps an existing disk `branch_ci` section; a branch entry survives a save
  whose snapshot has no PR for it; an expired disk entry is dropped on save.
- `load(bypass_prs=frozenset({5}))` keeps the branch entry (served, and still on disk after save).
- Malformed `branch_ci` on disk (`[]`; `{"5-x": []}`) → ignored, fetched and saved well-shaped.
- Rate limit from `get_workflow_runs` → `GitHubRateLimitError`, `save()` writes nothing; server
  error propagates, nothing stored.
- Unit tests for `_fetch_ci_status(repo, None, "5-x")` (called with `branch=`, result shape) and
  `_valid_branch_ci` (non-dict → `{}`, non-dict entries dropped).

`test_pull_requests_mcp_coder_compat.py`: add a `4-fix` run payload (head SHA `sha4`, completed,
no PR in `get_pulls`) to the local `_RUNS` table — the mcp_coder table has runs on `1-fix`..`3-fix`
only. `branch_ci_status("4-fix")` against the fake returns that run's conclusion; a second call after
aging the snapshot makes no `branch=` listing call. Step 3's compat test still passes with the extra
row (a run without a PR only adds a marker).

## DATA
Top-level `branch_ci`: `{branch: {"fp": [marker | None], "value": CIStatusData (jobs=[]), "expires_at": str}}`.

## Checks
`run_format_code`; `run_mypy_check`; `run_ruff_check`; pytest on
`tests/github_operations/caching`, then the unit suite; `check_file_size` on `pull_requests.py`
and `_pr_fetch.py` (≤ 750). Commit: `feat(caching): cache branch CI status keyed by run marker`.
