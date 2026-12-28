# Summary — #530: `IssueManager.find_issue`, a lookup that returns None for a missing issue

## Goal

A caller that follows issue references from free text (consumer: mcp-coder
`analyse-issue`, MarcusJellinghaus/mcp_coder#2029) can ask "does this issue
exist?" without an `ERROR` (or `WARNING`) line in the log when it doesn't.
Jenkins marks a build UNSTABLE on such lines.

## Problem

`get_issue_or_raise` is decorated with `@log_function_call`. On a 404 the
decorator logs `ERROR` with a traceback before the caller can catch the
exception. `get_issue` is no alternative: it turns 404, 410, 5xx and network
errors alike into an empty IssueData and logs `ERROR`.

## Architectural / design changes

- One new public method, `IssueManager.find_issue(issue_number) -> IssueData | None`,
  in `IssueReadsMixin` next to `get_issue_or_raise`.
- Construction: `@log_function_call` around a call to the undecorated
  `_read_issue`; a `GithubException` whose `status` is 404 or 410 becomes
  `None`. Every other exception is re-raised, so the decorator logs it at
  `ERROR` with a traceback, exactly as for `get_issue_or_raise`. Same pattern
  as the 404/410 handling in `cache_links.py`.
- The status is checked, not the exception class: 410 has no class of its own.
- No own log line for a missing issue; the decorator's DEBUG lines suffice.
- The shared read code (`_read_issue`, `_read_issue_with_raw`,
  `_require_repository`, `_get_issue_checked`) is unchanged.
  `get_issue_or_raise` and `get_issue` keep their behaviour.
- Meaning of `None`: GitHub answered the issue read itself with 404 or 410.
  An inaccessible repository is caught by the repository lookup and raises
  `RuntimeError`, so it never becomes `None`. Accepted limit: if access to the
  repository is lost after it was looked up and cached, the issue read's 404
  also returns `None`; no extra request tells these apart (stated in the
  docstring).
- Pull request numbers are accepted (no `reject_pull_request`), as in
  `get_issue_or_raise`.
- Rate limits raise PyGithub's exception unchanged.

## Files to modify

| File | Change |
|------|--------|
| `src/mcp_workspace/github_operations/issues/issue_reads_mixin.py` | add `find_issue`; update module, class and `_read_issue` docstrings ("all reads raise" no longer holds) |
| `tests/github_operations/issues/test_raising_reads.py` | add `TestFindIssue`; add a 404-logs-ERROR test to `TestGetIssueOrRaise` |
| `docs/release-notes.md` | new entry at the top |

No files or folders are created besides these plan files.

## Steps

1. [step_1.md](./step_1.md) — `find_issue` with its tests, docstrings and release note (one commit).
