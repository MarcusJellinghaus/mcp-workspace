# Step 1 — Module split (refactor only)

## LLM prompt
Read `pr_info/steps/summary.md` (section "Module split") and this file. Move the module-level
helpers of `caching/pull_requests.py` into a new private module `caching/_pr_fetch.py` without
changing behaviour. Update test imports. Run format, mypy, ruff, pytest; commit as one commit.

## Precondition
If `src/mcp_workspace/github_operations/caching/pull_requests.py` does not define `_parse_pr`,
`_fetch_open_prs`, `_fetch_ci_status`, `_valid_snapshot`, `_valid_results`, `_logins`,
`_LIST_FIELDS` and `OpenPullRequest`, write one line to `pr_info/.blocked.txt` and stop.

## WHERE
- new: `src/mcp_workspace/github_operations/caching/_pr_fetch.py`
- modified: `src/mcp_workspace/github_operations/caching/pull_requests.py`
- modified: `tests/github_operations/caching/test_pull_requests_snapshot.py`,
  `tests/github_operations/caching/test_pull_requests_results.py`

## WHAT
Move unchanged (code, docstrings, comments) into `_pr_fetch.py`:
- `class OpenPullRequest(TypedDict)`, `_LIST_FIELDS`, `_logins(pr, name)`, `_parse_pr(pr)`,
  `_fetch_open_prs(repo)`, `_fetch_ci_status(repo, head_sha, branch)`,
  `_valid_snapshot(value)`, `_valid_results(value)`.

`_pr_fetch.py` module docstring: one line, e.g. "Parse, fetch and validate helpers for
`PullRequestCache`; undecorated, errors propagate."

## HOW
- `_pr_fetch.py` imports what the moved code needs (`BadAttributeException`, `PullRequest`,
  `Repository`, `parse_iso_timestamp`, `CIStatusData`, `RunData`, `aggregate_conclusion`,
  `normalize_author_association`, `Any`, `NotRequired`, `TypedDict`). It must not import
  `pull_requests` (no cycle).
- `pull_requests.py`:
  ```python
  from ._pr_fetch import (
      _LIST_FIELDS, OpenPullRequest, _fetch_ci_status, _fetch_open_prs,
      _valid_results, _valid_snapshot,
  )
  __all__ = ["PRS_CACHE_VERSION", "OpenPullRequest", "PullRequestCache"]
  ```
  Drop imports that became unused there. Keep `_save_cache_file`, `_pr_feedback_sources` and
  `EventsMixin` imports and their module-attribute call style unchanged.
- Tests: import `_LIST_FIELDS`, `_fetch_open_prs`, `_parse_pr` (snapshot tests) and
  `_fetch_ci_status` (results tests) from `mcp_workspace.github_operations.caching._pr_fetch`;
  `OpenPullRequest`, `PullRequestCache`, `PRS_CACHE_VERSION` stay imported from `pull_requests`.
  `_SAVE_TARGET` (`...caching.pull_requests._save_cache_file`) stays.

## TDD
Pure refactor: no new tests. The existing caching tests are the safety net and must pass unchanged
apart from the import lines.

## DATA
No data or behaviour change.

## Checks
`run_format_code`; `run_mypy_check`; `run_ruff_check`;
`run_pytest_check(markers=["not git_integration and not github_integration"], extra_args=["tests/github_operations/caching"])`,
then the unit suite. Commit: `refactor(caching): move PR cache fetch helpers to _pr_fetch`.
