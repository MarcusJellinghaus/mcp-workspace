# Step 4 — `github_issue_view` and `github_issue_list` report failed reads

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_4.md` only.
> Steps 1–3 are already done (`_require_repository`, `get_issue_or_raise`,
> `get_comments_or_raise`, `github_read_error`).
> Write the tests first, then the code. Run the project's checks; all must pass.
> Make exactly one commit for this step.

## Precondition

`IssueManager.get_issue_or_raise`, `IssueManager.get_comments_or_raise` and
`_github_common.github_read_error` exist. If any is missing, write one line to
`pr_info/.blocked.txt` and stop.

## Goal

- A failed issue or comment read makes `github_issue_view` return an error with a
  short reason; "not found" only for a 404/410 on the issue. No `body_file` is
  written on failure; `include_comments=False` makes no comment request.
- A failed listing makes `github_issue_list` return an error instead of
  "No issues found".

## WHERE

- `src/mcp_workspace/toolset/github_read.py` — `github_issue_view`, `github_issue_list`
- `src/mcp_workspace/github_operations/formatters.py` — comment in `format_issue_list`
- Tests (update): `tests/github_operations/test_github_read_tools_issues.py`,
  `tests/github_operations/test_github_read_tools_dependencies.py`,
  `tests/github_operations/test_github_read_tools_reference.py`,
  `tests/toolset/test_github_issue_view_body_file.py`
- Tests (new): `tests/github_operations/test_github_read_tools_errors.py`

## WHAT / HOW

### `github_issue_view`

Replace

```python
issue = manager.get_issue(number)
if not issue["number"]:
    full_name = repo_full_name(manager)
    if full_name is None:
        return repo_access_error(manager)
    return f"Error: Issue #{number} not found in {full_name}"
comments = manager.get_comments(number) if include_comments else []
```

with

```python
try:
    issue = manager.get_issue_or_raise(number)
    comments = manager.get_comments_or_raise(number) if include_comments else []
except Exception as e:  # pylint: disable=broad-exception-caught
    return github_read_error(e, manager, number)
```

Everything after it stays; `body_file` is still written only after every fetch.
Add to the `Returns:` docstring: a failed read returns an error, never an empty view.

### `github_issue_list`

- Call `manager._list_issues_no_error_handling(...)` (same keyword arguments as the
  current `list_issues` call; `# pylint: disable=protected-access`) inside a `try`
  whose `except Exception as e` returns `github_read_error(e, manager)`.
- For an empty result use `full_name = manager.repo_identifier.full_name`; drop the
  `repo_full_name` / `repo_access_error` branch.
- Add to the `Returns:` docstring: a failed listing returns an error, not "No issues found".

### Imports

Add `github_read_error` to the `_github_common` import list; drop names that become
unused in `github_read.py` (`repo_full_name` and/or `repo_access_error` only if no
other tool in the file uses them — `github_pr_view` and `github_search` still use
`repo_access_error`).

### `formatters.py`

Rewrite the comment above `if not issues:` in `format_issue_list`: emptiness is
judged on the over-fetched list; the caller passes only a successful listing, so an
empty list means no issue matched. Remove the sentence about a swallowed API failure.

## ALGORITHM (view)

```
target = check_body_target(...) if body_file else None
manager = issue_manager(ctx, reference_name)
try: issue, comments = raising reads
except Exception as e: return github_read_error(e, manager, number)
... unchanged rendering, save_body last ...
```

## DATA

Both tools still return `str`. New error shapes come from `github_read_error` (step 3).

## Existing tests to update

Only the `github_issue_view` / `github_issue_list` tests; other tools keep their mocks.

- Rename mock configuration: `get_issue` → `get_issue_or_raise`,
  `get_comments` → `get_comments_or_raise`, `list_issues` →
  `_list_issues_no_error_handling` (including `assert_called_*` checks and
  `_configure_manager` in the reference tests). An unconfigured `MagicMock` method
  returns a truthy mock, so every renamed read must be configured.
- "Not found" tests: replace `number=0` data with
  `side_effect = GithubException(404, {"message": "Not Found"}, None)` and set
  `repo_identifier.full_name = "owner/repo"`; expected text is unchanged.
- "Repo unreachable" tests (`test_github_issue_view_not_found_repo_unreachable`,
  `test_github_issue_list_empty_repo_unreachable`): keep the API base URL in the
  expected text. Set
  `side_effect = RuntimeError("Failed to get repository (tried https://gitlab.com/api/v3): network error: ConnectionError")`;
  expected
  `Error: Failed to get repository (tried https://gitlab.com/api/v3): network error: ConnectionError`.
- `test_github_issue_list_empty`: set `repo_identifier.full_name = "owner/repo"`
  instead of `_get_repository.return_value.full_name`.
- `test_github_issue_view_body_file.py`: parametrize `test_api_error_writes_nothing`
  over `get_issue_or_raise` / `get_comments_or_raise` (still `Error: boom`);
  adapt `test_not_found_writes_nothing` as above.

## New tests (write first) — `tests/github_operations/test_github_read_tools_errors.py`

Patch `mcp_workspace.github_operations.issues.IssueManager` and stub
`query_issue_prs` as `test_github_read_tools_issues.py` does.

View:
- `get_issue_or_raise` raises `requests.exceptions.ConnectionError` →
  `Error: network error: ConnectionError`; result does not contain "not found";
  `_get_repository` not called.
- 404 → `Error: Issue #N not found in owner/repo`; 410 → same.
- `GithubException(502, ...)` → `Error: GitHub API error 502: ...`.
- Issue loads, `get_comments_or_raise` raises `ConnectionError` → error result, no
  issue text in it, and with `body_file` set no file is written.
- `include_comments=False` with `get_comments_or_raise` raising → view succeeds,
  `get_comments_or_raise` not called.
- Rate-limit `GithubException` from `get_issue_or_raise` → same text as `tool_error`.

List:
- `_list_issues_no_error_handling` raises `ConnectionError` →
  `Error: network error: ConnectionError`, not "No issues found".
- Repository `RuntimeError` → `Error: Failed to get repository (tried <api url>): ...`.
- Empty list → `No issues found in owner/repo.` with `_get_repository` not called.

## Size guard

If `src/mcp_workspace/toolset/github_read.py` would exceed 750 lines after the
change, write one line to `pr_info/.blocked.txt` and stop.
