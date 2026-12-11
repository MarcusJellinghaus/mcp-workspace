# Step 4 — Cached branch CI

## LLM prompt
Read `pr_info/steps/summary.md` (section "Branch CI stored in `results` under a prefixed key") and
this file. Add `PullRequestCache.branch_ci_status(branch)`, stored in `results` under
`"branch:<branch>"` with the branch's run marker as fingerprint. Tests first, then implementation.
Run format, mypy, ruff, pytest; commit as one commit.

## Precondition
If `PullRequestCache._run_markers` (step 3) does not exist, write one line to
`pr_info/.blocked.txt` and stop.

## WHERE
- modified: `src/mcp_workspace/github_operations/caching/_pr_fetch.py`
- modified: `src/mcp_workspace/github_operations/caching/pull_requests.py`
- new: `tests/github_operations/caching/test_pull_requests_branch_ci.py`
- modified: `tests/github_operations/caching/test_pull_requests_mcp_coder_compat.py` (one test)

## WHAT
`_pr_fetch.py` — generalise, keeping the positional order:
```python
def _fetch_ci_status(repo: Repository, head_sha: str | None, branch: str) -> tuple[CIStatusData, bool]
```
- `head_sha` given → `repo.get_workflow_runs(head_sha=head_sha)[:25]` (unchanged).
- `head_sha is None` → `filter_runs_by_head_sha(list(repo.get_workflow_runs(branch=branch)[:25]))`
  (`# type: ignore[arg-type]` as in `ci_results_manager`); `commit_sha` = `runs[0].head_sha`.
- Rest unchanged: no runs → `({run: {}, jobs: []}, False)`; never `run.jobs()`.

`pull_requests.py`:
```python
_BRANCH_KEY_PREFIX = "branch:"

def branch_ci_status(self, branch: str) -> CIStatusData:
    """Return the aggregate CI status of the branch's newest commit (no PR needed), without jobs.
    Stored when final or "no runs"; fingerprint = the branch's run marker. Raises
    GitHubRateLimitError (save() then a no-op); other errors propagate."""
    return self._guarded(self._branch_ci_status, branch)
```
- `_cached(self, key: str, slot, fp)` and `_store(self, key: str, slot, fp, value, *, problem=False)`:
  first parameter becomes the result key; PR slot methods pass `str(pr["number"])`.
- `save()` prune line:
  `results = {k: v for k, v in results.items() if k in snapshot["prs"] or k.startswith(_BRANCH_KEY_PREFIX)}`
  (comment: branch entries have no PR; they are pruned by expiry only).

## HOW
- `_guarded` wraps the call (rate limit → `GitHubRateLimitError`, `_rate_limited = True`).
- No change to the save no-op check, `_store`'s snapshot guarantee, or bypass handling
  (`bypass_prs` hold PR numbers, so branch keys are never bypassed).
- `get_latest_ci_status` in `ci_results_manager.py` is not touched.

## ALGORITHM
```
key = _BRANCH_KEY_PREFIX + branch
fp = [self._run_markers()["by_branch"].get(branch)]
hit, value = self._cached(key, "ci", fp); if hit: return value
status, final = _fetch_ci_status(self._repository(), None, branch)
if final or not status["run"]: self._store(key, "ci", fp, status)
return status
```

## TDD — tests first (`test_pull_requests_branch_ci.py`, using `_Env`)
- Final result stored under `results["branch:5-x"]["ci"]`; next run (snapshot within window, and
  after `_age_snapshot()` with unchanged `updated_at`) → no new `get_workflow_runs` call.
- "No runs" (`env.runs = []`) stored and reused.
- Not final (`in_progress`, `queued`; and failure + in_progress) → not stored, fetched each run.
- Marker change (`updated_at` changed, `_age_snapshot()`) → fetched again.
- `get_workflow_runs` called with `branch="5-x"` only (no `head_sha`); `run.jobs` never called
  (helper's `_run()` already raises on `jobs()`).
- Newest-SHA filter: runs on two SHAs → `run_ids` / `commit_sha` of the first run's SHA only.
- Branch-only run (no `find_pr`) → file has a snapshot and the branch entry.
- A branch entry survives a later normal save whose snapshot has no PR for it; an expired branch
  entry is dropped on save.
- `load(bypass_prs=frozenset({5}))` keeps the branch entry.
- Rate limit from `get_workflow_runs` → `GitHubRateLimitError`, `save()` writes nothing; server
  error propagates, nothing stored.
- Unit tests for `_fetch_ci_status(repo, None, "5-x")`: called with `branch=`, result shape.

`test_pull_requests_mcp_coder_compat.py`: `branch_ci_status("4-fix")` against the fake (a branch
whose runs are in the table) returns the run's conclusion; a second call after aging the snapshot
makes no `branch=` listing call.

## DATA
Result key `"branch:<branch>"`, slot `"ci"`, value `CIStatusData` (`jobs=[]`), fp `[marker | None]`.

## Checks
`run_format_code`; `run_mypy_check`; `run_ruff_check`; pytest on
`tests/github_operations/caching`, then the unit suite; `check_file_size` on `pull_requests.py`
(≤ 750). Commit: `feat(caching): cache branch CI status keyed by run marker`.
