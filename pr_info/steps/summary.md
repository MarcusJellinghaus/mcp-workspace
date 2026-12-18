# Summary — #502: "Comment" reviews in PR feedback; repo-level security alerts; CI aggregate for finished runs

Spec: GitHub issue #502 **plus its two comments** (the comments win where they differ
from the body: `get_repo_alerts(manager, force=False)`, `RepoAlerts.fetched_at`,
`state=open`, reads outside the lock, all-or-nothing per call, no package exports).

## Goals

1. **CI aggregate** — `aggregate_conclusion` stops reporting `in_progress` for finished
   runs; `startup_failure` / `action_required` / `stale` become failures, `neutral` /
   `skipped` count as success, `waiting` / `requested` stay in progress.
2. **"Comment" reviews** — `PRFeedback.commented_reviews` (non-empty `COMMENTED`
   review bodies), cached with the rest of `feedback()`, rendered by
   `check_branch_status` as `[review comment]` lines.
3. **Repo security alerts** — new `caching/repo_alerts.py` with
   `get_repo_alerts(manager, force=False) -> RepoAlerts` for Dependabot, secret
   scanning and code scanning (default branch), cached on disk, shared by the hub and
   the coordinator of mcp_coder.

## Architectural / design changes

### CI aggregate (`ci_results_manager.aggregate_conclusion`)

The rule is inverted from "list the failures" to "list the successes":

```
OK = {"success", "neutral", "skipped"}
failed  = any("action_required" in (r.status, r.conclusion)
              or (r.status == "completed" and r.conclusion is not None
                  and r.conclusion not in OK))
running = any(r.status != "completed" or r.conclusion is None)
failed → ("failure","completed"); running → (None,"in_progress"); else ("success","completed")
```

- Covers `startup_failure`, `action_required`, `stale` and any future GitHub
  conclusion; a completed run with a `None` conclusion stays in progress, as today.
- Priority unchanged: failure wins over not-completed (relied on by `_fetch_ci_status`).
- Return shape unchanged (`"failure"` / `"success"` / `None`); no caller changes.
  Old CI cache entries age out on their own — no version bump.

### Commented reviews

- `pr_types.CommentedReviewData = ChangesRequestedData` (alias: identical fields
  `author`, `body`, `submitted_at`, `author_association`; a name mcp_coder can re-export).
- `PRFeedback` gets the required key `commented_reviews: list[CommentedReviewData]`.
- The review GraphQL query gains `reviews(states: [COMMENTED], last: 100)` under the
  same `@include(if: $includeReviews)` as `latestOpinionatedReviews` → first page only.
- A shared `_review_entry(node)` helper builds the review dict for both
  `_parse_changes_requested` and the new `_parse_commented_reviews` (which drops null
  nodes and bodies empty after `strip()` — every thread reply creates an empty one).
- `fetch_review_data` returns a 6-tuple:
  `(threads, resolved_count, changes_requested, commented_reviews, approvals, error)`.
- `PullRequestCache._feedback`: a stored value without `"commented_reviews"` is a miss
  (no cache-version bump). `_feedback_problem` is unchanged (not blocking).
- `format_pr_feedback`: `[review comment]` lines just before `[comment]` lines, trust-
  filtered, withheld count kind `"review comment"`, part of the "clean" check;
  `blocks_merge` unchanged.

### Repo alerts (`github_operations/caching/repo_alerts.py`)

- One public function `get_repo_alerts(manager: BaseGitHubManager, force: bool = False) -> RepoAlerts`.
- TypedDicts `RepoAlertItem`, `RepoAlertKind`, `RepoAlerts` (three kinds + `fetched_at`).
- One generic reader `_read_kind(repo, path, params, to_item)` driven by a 3-row table;
  each request uses `state=open`, `per_page=100`; `truncated` from the `Link` header
  (`rel="next"`); `count = len(page)`; `items` capped at 5; secret scanning sends
  `hide_secret=true` and only whitelisted fields are read.
- 403 / 404 (via `_pr_feedback_sources.alert_skip_status`) → `unavailable =
  "<status>: <GitHub message>"`; a rate limit raises `GitHubRateLimitError`
  (`rate_limit_guard`); other errors propagate. Errors store nothing.
- Reads happen first, outside the lock; the whole entry is then written with
  `run_locked(path, lambda: _save_cache_file(...))` — no merge, the entry is replaced.
  A busy lock skips the write; the fresh result is still returned.
- Cache file `cache_file_path(repo, "alerts")`, `REPO_ALERTS_CACHE_VERSION = 1`, one
  expiry for the entry: `new_expiry(now, PROBLEM_MAX_AGE)`. A loaded entry is used when
  `force` is False, `expires_at` is in the future and the shape check passes (`alerts`
  dict with `fetched_at` and the three kinds); anything else is a miss.
- Repository not accessible (`_get_repository()` is None): every kind
  `unavailable="repository not accessible"`, **not stored** (the cause may be transient).
- No package-level export: `caching/__init__.py` stays import-free; mcp_coder imports
  `caching.repo_alerts` and `pr_types` directly through its shim.

## Files

### Modified

| File | Change |
|------|--------|
| `src/mcp_workspace/github_operations/ci_results_manager.py` | new `aggregate_conclusion` rule |
| `src/mcp_workspace/github_operations/pr_types.py` | `CommentedReviewData` alias, `PRFeedback.commented_reviews` |
| `src/mcp_workspace/github_operations/_pr_feedback_sources.py` | query, `_review_entry`, `_parse_commented_reviews`, 6-tuple |
| `src/mcp_workspace/github_operations/pr_feedback_mixin.py` | `commented_reviews` in empty / failure / result paths |
| `src/mcp_workspace/github_operations/caching/pull_requests.py` | entry without `commented_reviews` = miss |
| `src/mcp_workspace/checks/pr_feedback.py` | `[review comment]` rendering |
| `tests/github_operations/test_ci_results_manager_aggregation.py` | aggregate cases |
| `tests/github_operations/test_pr_feedback_approvals.py` | 6-tuple unpacking |
| `tests/github_operations/caching/_pr_cache_test_helpers.py` | `_feedback()` gains the key |
| `tests/checks/test_branch_status_pr_feedback.py` | `_empty_feedback()` gains the key |
| `tests/github_operations/caching/test_pull_requests_results.py` | entry without `commented_reviews` = miss |
| `docs/verify.md` | read permissions in § GITHUB SECURITY |
| `docs/release-notes.md` | entry for #502 |

### Created

| File | Purpose |
|------|---------|
| `src/mcp_workspace/github_operations/caching/repo_alerts.py` | repo alerts API + cache |
| `tests/github_operations/test_pr_feedback_commented_reviews.py` | parser / fetch / collect tests |
| `tests/checks/test_pr_feedback_commented_reviews.py` | rendering tests |
| `tests/github_operations/caching/test_repo_alerts.py` | repo alerts tests |

## Steps

1. [step_1.md](./step_1.md) — CI aggregate rule.
2. [step_2.md](./step_2.md) — commented reviews: data, cache miss, rendering.
3. [step_3.md](./step_3.md) — repo alerts module, docs, release notes.
