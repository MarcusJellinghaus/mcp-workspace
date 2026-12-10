# Step 1 — PR-only fingerprints

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_1.md`) only.
> TDD: write the tests first, run them (they must fail), then implement. Follow `.claude/CLAUDE.md`
> (MCP tools only). Run format, mypy, ruff and the pytest commands listed below; all must pass.
> Commit once with the message given below, passing explicit `paths`.

## Precondition

If `src/mcp_workspace/github_operations/caching/pull_requests.py` has no method
`_mergeable_state(self, pr: OpenPullRequest, issue: IssueData)`, write one line to
`pr_info/.blocked.txt` and stop.

## WHERE

- `src/mcp_workspace/github_operations/caching/pull_requests.py`
- `tests/github_operations/caching/_pr_cache_test_helpers.py`
- `tests/github_operations/caching/test_pull_requests_bypass_and_pr_only.py` (new)

## WHAT

```python
def _fp_root(pr: OpenPullRequest, issue: IssueData | None) -> str | None:
    """Fingerprint position 0: the issue's ``updated_at``, else the PR's own."""

# public — default None, positional callers unchanged
def mergeable_state(self, pr: OpenPullRequest, issue: IssueData | None = None) -> str | None
def ci_status(self, pr: OpenPullRequest, issue: IssueData | None = None) -> CIStatusData
def alerts(self, pr: OpenPullRequest, issue: IssueData | None = None) -> AlertsResult
def feedback(self, pr: OpenPullRequest, issue: IssueData | None = None) -> PRFeedback
# private — same type, no default
def _mergeable_state(self, pr, issue: IssueData | None) -> str | None
def _ci_status(self, pr, issue: IssueData | None) -> CIStatusData
def _alerts(self, pr, issue: IssueData | None) -> AlertsResult
def _feedback(self, pr, issue: IssueData | None) -> PRFeedback
```

`label_events` / `_label_events` stay unchanged (required issue).

Test helper: `_one_run(env, method, pr, issue: IssueData | None)`.

## HOW

- Replace `issue["updated_at"]` with `_fp_root(pr, issue)` in the four private slot methods
  (not in `_label_events`).
- `_alerts` keeps calling `self._ci_status(pr, issue)` — the same `issue` (possibly None), so
  its CI fingerprint matches.
- Public docstrings: one line each — "Without ``issue`` the fingerprint uses the PR's
  ``updated_at``."
- Module docstring: change "a fingerprint ``fp`` that starts with the issue's ``updated_at``"
  to "... that starts with the issue's ``updated_at`` (the PR's own without an issue)".

## ALGORITHM

```
_fp_root(pr, issue):
    return issue["updated_at"] if issue is not None else pr["updated_at"]
_ci_status / _alerts:  fp = [_fp_root(pr, issue), pr["head_sha"]]
_mergeable_state:      fp = [_fp_root(pr, issue), pr["head_sha"], base_tip]
_feedback:             fp = [_fp_root(pr, issue), pr["updated_at"]]
```

## DATA

Stored entry unchanged: `{"fp": [...], "value": ..., "expires_at": ...}`. Without an issue,
`fp[0] == pr["updated_at"]`; feedback `fp == [pr.updated_at, pr.updated_at]`.

## Tests (new file `test_pull_requests_bypass_and_pr_only.py`)

Module docstring: tests for PR-only fingerprints and for bypassing cached results.
Fixture `fetch`: patch
`mcp_workspace.github_operations._pr_feedback_sources.fetch_code_scanning_alerts`
(return `[]`), as in `test_pull_requests_alerts.py`.

Class `TestPrOnlyFingerprint`, parametrized over `(method, slot, counter)` where `counter(env, fetch)`
returns the fetch count:
- `mergeable_state` / `mergeable_state` / `env.repo.get_pull.call_count`
- `ci_status` / `ci` / `env.repo.get_workflow_runs.call_count`
- `alerts` / `alerts` / `fetch.call_count`
- `feedback` / `feedback` / `env.manager._collect_pr_feedback.call_count`

Tests:
1. `test_cached_without_issue` — two `_one_run(env, method, _open_pr(), None)` → counter 1;
   stored `fp[0] == _PR_UPDATED`.
2. `test_pr_updated_at_change_refetches` — second run with `_open_pr(updated_at="later")` → counter 2.
3. `test_with_and_without_issue_replace_each_other` — runs with `_issue()`, `None`, `_issue()` →
   counter 3.

Single tests:
4. `test_feedback_fp_is_pr_updated_at_twice` — stored feedback `fp == [_PR_UPDATED, _PR_UPDATED]`.
5. `test_alerts_without_issue_final_and_ci_fetched_once` — one cache: `ci_status(pr)` then
   `alerts(pr)` → `final is True`, `get_workflow_runs.call_count == 1`, fetch called once.

Existing tests (positional `(pr, issue)`) cover unchanged behaviour with an issue.

## Checks

```
mcp__mcp-tools-py__run_format_code
mcp__mcp-tools-py__run_mypy_check
mcp__mcp-tools-py__run_ruff_check
mcp__mcp-tools-py__run_pytest_check(markers=["not git_integration and not github_integration"], extra_args=["tests/github_operations/caching"])
```

## Commit

`feat(caching): PR-only fingerprints for PullRequestCache slot methods`
