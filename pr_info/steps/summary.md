# Summary — #479 PR results stay current

Issue: #479 (part of MarcusJellinghaus/mcp_coder#1719; followed by mcp_coder#1744).
Module: `src/mcp_workspace/github_operations/caching/pull_requests.py` (`PullRequestCache`).

## Goal

1. **CI change detection** — one repo-wide workflow-run listing per snapshot (2 requests) yields a
   *run marker* per head SHA and per branch. The marker joins the `ci` and `alerts` fingerprints, so
   a re-run / new run / finished run on the same SHA is seen on the next snapshot instead of after 6 h.
2. **Cached branch CI** — new `PullRequestCache.branch_ci_status(branch)` (branch without a PR),
   fingerprint = the branch's run marker; only final results and "no runs" are stored.
   `CIResultsManager.get_latest_ci_status` stays live.
3. **Short expiry for problem results** — `PROBLEM_MAX_AGE` (10 min, jittered 7.5–10 min) for
   `alerts` with open alerts, `feedback` with unresolved threads / changes requested,
   `mergeable_state == "blocked"`. Clean results keep `MAX_AGE` (6 h).
4. **Docs** — module docstring, README "GitHub caches", `docs/release-notes.md`.

## Architectural / design changes

### Module split (needed for the 750-line cap in `ci.yml`)
- New private module `caching/_pr_fetch.py` holds the module-level parse / fetch / validate helpers:
  `OpenPullRequest`, `_LIST_FIELDS`, `_logins`, `_parse_pr`, `_fetch_open_prs`, `_fetch_ci_status`,
  `_fetch_run_markers` (new), `_valid_snapshot`, `_valid_results`.
- `pull_requests.py` keeps `PullRequestCache`, `save()`, `_fp_root`, `PRS_CACHE_VERSION`, and
  re-exports `OpenPullRequest` via `__all__` (mypy strict, no implicit re-export; mcp_coder imports
  `OpenPullRequest` and `PullRequestCache` from `caching.pull_requests`).
- Calls to `_pr_feedback_sources.fetch_code_scanning_alerts` and `EventsMixin.get_issue_events`
  stay module-attribute calls inside `pull_requests.py` (mcp_coder patch targets).
  `_save_cache_file` stays imported into `pull_requests.py` (snapshot-test patch target).

### Snapshot gains an optional `runs` key
```json
"snapshot": {
  "fetched_at": "...", "prs": {...}, "base_tips": {...},
  "runs": {"by_sha": {"<sha>": "<max run updated_at>"}, "by_branch": {"<branch>": "<max run updated_at>"}}
}
```
- Listed lazily (like `base_tips`) on the first `ci_status`, `alerts` or `branch_ci_status` call of a
  snapshot; sets `_snapshot_dirty`. List-only callers (`find_pr`, `open_prs`) never list runs.
- Listing = raw `repo.requester.requestJsonAndCheck("GET", f"{repo.url}/actions/runs", parameters=...)`,
  twice: `{"per_page": 100, "exclude_pull_requests": 1}` and the same plus `"status": "in_progress"`.
  Raw JSON dicts are read (only `head_sha`, `head_branch`, `updated_at`): no `WorkflowRun` objects,
  no lazy GETs, no `PaginatedList` per-page override, and `get_workflow_runs` call counts stay
  per-PR only (existing count assertions stay valid).
- Marker = max raw ISO `updated_at` string. Absent SHA / branch → `.get()` → `None` (MAX_AGE only).
- `_valid_snapshot` keeps `runs` only when it is a dict with dict `by_sha` and `by_branch`; otherwise
  the key is omitted (lazy re-list). No `runs` key is ever written as `None`.
- `_merged_snapshot` tie branch keeps disk `runs`, else mine (like tips). No `PRS_CACHE_VERSION` bump.

### Fingerprints
| Slot | Fingerprint (new) |
|---|---|
| `ci`, `alerts` | root, PR `head_sha`, `runs.by_sha[head_sha]` (or `None`) — identical for both |
| branch CI (`"branch:<name>"`, slot `ci`) | `runs.by_branch[branch]` (or `None`) |
| others | unchanged |

### Branch CI stored in `results` under a prefixed key (KISS)
- `_cached` / `_store` take a string key instead of a PR. PR slots use `str(pr["number"])`; branch CI
  uses `"branch:<branch>"`, slot `"ci"`.
- `save()` prune: keep `k in snapshot["prs"] or k.startswith("branch:")` → branch entries get
  expiry-only pruning. The existing save no-op check (`_fetched_results`), the snapshot guarantee in
  `_store()` (a branch-only run saves a snapshot) and the bypass logic (`bypass_prs` are PR numbers)
  need no change.
- Deliberate simplification of the issue's "own top-level section" decision: same behaviour, no
  second loaded/fetched dict pair, no second merge loop.
- `_fetch_ci_status(repo, head_sha: str | None, branch)` serves both: with `head_sha` it lists by SHA
  (unchanged); with `None` it lists `get_workflow_runs(branch=...)`, keeps the first 25 and filters to
  the newest SHA (`filter_runs_by_head_sha`). Never `run.jobs()`; `jobs=[]`.
- Branch CI stores when `final or not status["run"]` (final or "no runs"); non-final is fetched live.

### Expiry
- `_store.py`: `PROBLEM_MAX_AGE = timedelta(minutes=10)` next to `MAX_AGE`.
- `PullRequestCache._store(..., *, problem: bool = False)` → `new_expiry(utc_now(), PROBLEM_MAX_AGE if problem else MAX_AGE)`.
  Callers pass one-line expressions (no separate predicate functions).

## Request cost (unchanged from the issue)
+2 requests per repo per snapshot, only when a CI / alerts / branch-CI call needs them.

## Files

| Path | Change |
|---|---|
| `src/mcp_workspace/github_operations/caching/_pr_fetch.py` | **new** — moved helpers + `_fetch_run_markers`, generalised `_fetch_ci_status` |
| `src/mcp_workspace/github_operations/caching/pull_requests.py` | modified — imports, `__all__`, `_run_markers`, fingerprints, `branch_ci_status`, `_cached`/`_store` keys + `problem`, save prune, tie merge, docstring |
| `src/mcp_workspace/github_operations/caching/_store.py` | modified — `PROBLEM_MAX_AGE` |
| `tests/github_operations/caching/_pr_cache_test_helpers.py` | modified — `_run()` fields, fake requester, `repo.url` |
| `tests/github_operations/caching/test_pull_requests_snapshot.py` | modified — private imports from `_pr_fetch` |
| `tests/github_operations/caching/test_pull_requests_results.py` | modified — `_fetch_ci_status` import; steady-state `method_calls` 2 → 4 |
| `tests/github_operations/caching/test_pull_requests_alerts.py` | modified — steady-state `method_calls` 1 → 3 |
| `tests/github_operations/caching/test_store.py` | modified — `PROBLEM_MAX_AGE` jitter range |
| `tests/github_operations/caching/test_pull_requests_expiry.py` | **new** — problem-result expiry |
| `tests/github_operations/caching/test_pull_requests_run_markers.py` | **new** — listing, markers, fingerprints, merge |
| `tests/github_operations/caching/test_pull_requests_branch_ci.py` | **new** — branch CI |
| `tests/github_operations/caching/test_pull_requests_mcp_coder_compat.py` | **new** — mcp_coder warm-cache fake shape |
| `README.md` | modified — "GitHub caches" |
| `docs/release-notes.md` | modified — new entry |

## Steps
1. `step_1.md` — module split (refactor only).
2. `step_2.md` — `PROBLEM_MAX_AGE` and short expiry for problem results.
3. `step_3.md` — run listing, markers in `ci` / `alerts` fingerprints.
4. `step_4.md` — cached branch CI.
5. `step_5.md` — docs.

## Checks per step
`run_format_code`, then `run_mypy_check`, `run_ruff_check`, `run_pytest_check` (changed test files,
then the unit suite `markers=["not git_integration and not github_integration"]`).
`pull_requests.py` and `_pr_fetch.py` must each stay ≤ 750 lines (`check_file_size`).
