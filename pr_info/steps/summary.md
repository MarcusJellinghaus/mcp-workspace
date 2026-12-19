# Summary — #510: Failed GitHub reads look like "not found" or "no comments"

## Problem

On a weak connection `github_issue_view` reports `Error: Issue #N not found in owner/repo`
for an issue that exists, and drops its comments without a hint; `github_issue_list`
shows "No issues found". Two causes:

1. `_handle_github_errors` turns every error except rate limits, 401/403 and
   `ValueError` into a default (`number == 0`, `[]`).
2. `BaseGitHubManager._get_repository` swallows network errors, stores the reason in
   `_last_repository_error` and returns `None`; the reads then return the default
   without any exception. `github_issue_view` then asks for the repository a second
   time and prints "not found" for an issue it never requested.

## Goal (from the issue's "Decided")

- A failed connection is reported as a failure, with a short reason.
- "Not found" only when GitHub says the issue doesn't exist (404/410 on the issue).
- Comments fail to load → the whole `github_issue_view` call fails, no `body_file`
  written; `include_comments=False` still works.
- Existing library callers keep working: `get_issue`, `get_comments`, `list_issues`
  keep their defaults.

## Design changes

### Library (`github_operations`)

- **`BaseGitHubManager._require_repository()`** — new. Returns the repository or
  raises `RuntimeError("Failed to get repository (tried <api_base_url>): <reason>")`
  using `repo_identifier.api_base_url` and `_last_repository_error`
  (`"Failed to get repository (tried <api_base_url>)"` when no reason is stored).
  The URL keeps a wrong host distinguishable from a missing repository, as
  `repo_access_error` does today. Rate-limit errors still propagate from
  `_get_repository` unchanged.
- **`IssueReadsMixin._read_issue(number, reject_pull_request=False)`** — new private
  helper holding the read `get_issue` and `_get_issue_no_error_handling` duplicate
  today (validation, `_require_repository()`, `_get_issue_checked`, optional
  pull-request check, allowlist, `issue_to_data`, `_parse_base_branch_fields`).
- **`IssueManager.get_issue_or_raise(number)`** (in `IssueReadsMixin`) — new public
  raising read: `_read_issue(number)`. Accepts PR numbers.
- **`IssueManager.get_comments_or_raise(number)`** (in `CommentsMixin`) — new public
  raising read; the current body of `get_comments`, with `_require_repository()`.
- **`get_issue` / `get_comments`** become thin wrappers that keep
  `@log_function_call` + `@_handle_github_errors(<same default>)` and call the
  raising read. Behaviour for existing callers is unchanged (the `RuntimeError`
  from `_require_repository` is swallowed into the same default).
- **`_list_issues_no_error_handling`** — its repository check uses
  `_require_repository()`, so the reason reaches the caller. No public raising list.
- **`_get_issue_no_error_handling`** (cache) — becomes
  `_read_issue(number, reject_pull_request=True)`; still rejects PR numbers before
  the trust lookup, and its repository error now carries the reason.
- The `issue_reads_mixin.py` module and `IssueReadsMixin` class docstrings no longer
  say the raising reads serve only the issue cache.

No new exception class: a repository failure is a plain `RuntimeError` and renders
through `tool_error`, exactly like any other unknown exception.

### Tools (`toolset`)

- **`github_read_error(exc, manager, number=None) -> str`** in
  `toolset/_github_common.py` — the single place that turns a failed read into text:
  1. rate limit → `tool_error(exc)` (unchanged; the cache relies on it)
  2. `GithubException` 404/410 and `number` given →
     `Error: Issue #N not found in {manager.repo_identifier.full_name}` (no request)
  3. other `GithubException` or `requests.exceptions.RequestException` (connection
     errors, timeouts, `RetryError` after server errors) →
     `Error: {_format_error_message(exc)}`
  4. anything else (`ValueError`, `IssueIdentityMismatchError`, repository
     `RuntimeError`, unknown errors) → `tool_error(exc)`
- **`github_issue_view`** reads through `get_issue_or_raise` and (when
  `include_comments`) `get_comments_or_raise` inside a narrow `try` that returns
  `github_read_error(...)`. The `number == 0` branch and the second repository
  request are removed.
- **`github_issue_list`** reads through `_list_issues_no_error_handling`; errors go
  through `github_read_error(exc, manager)`. An empty result names the repository
  via `manager.repo_identifier.full_name` (no request).
- `repo_access_error` / `repo_full_name` stay; other tools still use them.

### Accepted behaviour changes

- Repository failure in these two tools now reads
  `Error: Failed to get repository (tried <api url>): network error: ConnectionError`
  instead of `Error: Could not access repository (tried <api url>)`: same URL,
  plus the reason.
- Server errors after all retries arrive as `RetryError` and render as
  `network error: RetryError` (accepted by the issue).

## Files

### Modified

| File | Change |
|------|--------|
| `src/mcp_workspace/github_operations/base_manager.py` | add `_require_repository()` |
| `src/mcp_workspace/github_operations/issues/manager.py` | `get_issue` → wrapper; `_list_issues_no_error_handling` uses `_require_repository()` |
| `src/mcp_workspace/github_operations/issues/issue_reads_mixin.py` | add `_read_issue` and `get_issue_or_raise`; `_get_issue_no_error_handling` uses `_read_issue`; docstrings |
| `src/mcp_workspace/github_operations/issues/comments_mixin.py` | add `get_comments_or_raise`; `get_comments` → wrapper |
| `src/mcp_workspace/github_operations/formatters.py` | update the stale "swallowed API failure" comment in `format_issue_list` |
| `src/mcp_workspace/github_operations/__init__.py` | re-export `RequestException` (toolset may not import `requests`) |
| `src/mcp_workspace/toolset/_github_common.py` | add `github_read_error` |
| `src/mcp_workspace/toolset/github_read.py` | wire `github_issue_view` and `github_issue_list` |
| `tests/github_operations/test_github_read_tools_issues.py` | mocks renamed; not-found / unreachable tests adapted |
| `tests/github_operations/test_github_read_tools_dependencies.py` | mocks renamed |
| `tests/github_operations/test_github_read_tools_reference.py` | mocks renamed |
| `tests/toolset/test_github_issue_view_body_file.py` | mocks renamed; not-found test adapted |

### Created

| File | Content |
|------|---------|
| `tests/github_operations/test_base_manager_require_repository.py` | `_require_repository` tests (step 1; `test_base_manager.py` is already over the limit) |
| `tests/github_operations/issues/test_raising_reads.py` | issue/comment/list raising-read tests (steps 1–2) |
| `tests/toolset/test_github_read_error.py` | helper tests (step 3) |
| `tests/github_operations/test_github_read_tools_errors.py` | tool-level failure tests (step 4) |

New test files are used because `test_manager.py` (698) and
`test_github_read_tools_issues.py` (672) are close to the 750-line limit.

## Steps

1. `_require_repository()` + use in `_list_issues_no_error_handling`.
2. `get_issue_or_raise` / `get_comments_or_raise`; `get_issue` / `get_comments` become wrappers.
3. `github_read_error` helper.
4. Wire `github_issue_view` / `github_issue_list`, update tool tests and the formatter comment.
