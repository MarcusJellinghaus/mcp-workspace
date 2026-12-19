# Step 3 — `github_read_error`: one helper that turns a failed read into text

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_3.md` only.
> Write the tests first, then the code. Run the project's checks; all must pass.
> Make exactly one commit for this step.

## Goal

A single function decides how a failed issue read is shown to the tool user. It is
used by `github_issue_view` and `github_issue_list` in step 4.

## WHERE

- `src/mcp_workspace/toolset/_github_common.py` — new function next to `api_error` / `tool_error`
- `src/mcp_workspace/github_operations/__init__.py` — re-export `RequestException`
- Tests (new): `tests/toolset/test_github_read_error.py`

## WHAT

```python
def github_read_error(
    exc: Exception, manager: "IssueManager", number: int | None = None
) -> str:
    """Render a failed issue read as a caller-facing error string.

    Args:
        exc: The exception raised by the read.
        manager: Manager the read ran on; names the repository without a request.
        number: Issue number for a single-issue read; None for a listing.

    Returns:
        The rate-limit description for a rate limit; "Error: Issue #N not found
        in owner/repo" for a 404/410 on the issue; "Error: GitHub API error ..."
        or "Error: network error: <type>" for other GitHub and network errors;
        otherwise tool_error(exc).
    """
```

## HOW

- Re-export `RequestException` from `mcp_workspace.github_operations`, the same
  way `RetryError` is: import it in `github_operations/__init__.py`
  (`from requests.exceptions import RequestException`), add it to `__all__`, and
  name it in the comment about re-exported exceptions. `toolset` must not import
  `requests` — the `requests_isolation` contract in `.importlinter` forbids it,
  function-local imports included.
- Lazy imports inside the function (keeps PyGithub/requests off the startup path):
  `GithubException` and `RequestException` from `mcp_workspace.github_operations`,
  `_format_error_message` from `mcp_workspace.github_operations.base_manager`.
- Reuse `_rate_limit_message` and `tool_error` from the same module.
- The repository name comes from `manager.repo_identifier.full_name` — never
  `_get_repository()` (no second request after a failure).
- Do not apply `_format_error_message` to `RuntimeError`, `ValueError`,
  `IssueIdentityMismatchError` or unknown exceptions: it calls every
  non-`GithubException` a network error.

## ALGORITHM

```
if _rate_limit_message(exc) is not None: return tool_error(exc)
if isinstance(exc, GithubException) and exc.status in (404, 410) and number is not None:
    return f"Error: Issue #{number} not found in {manager.repo_identifier.full_name}"
if isinstance(exc, (GithubException, RequestException)):
    return f"Error: {_format_error_message(exc)}"
return tool_error(exc)
```

## DATA

Returns `str`. Examples:
- `Error: Issue #7 not found in owner/repo`
- `Error: GitHub API error 502: Bad Gateway`
- `Error: network error: ConnectionError`
- `Error: Failed to get repository (tried https://api.github.com): network error: ConnectionError` (repository `RuntimeError`, via `tool_error`)
- `Error: boom` (`RuntimeError("boom")`)

## Tests (write first) — `tests/toolset/test_github_read_error.py`

Use a `MagicMock` manager with `repo_identifier.full_name = "owner/repo"`.

- 404 with `number=7` → `Error: Issue #7 not found in owner/repo`; same for 410.
- 404 with `number=None` → `Error: GitHub API error 404: Not Found` (no "not found" wording for listings).
- `GithubException(500, {"message": "boom"})` → `Error: GitHub API error 500: boom`.
- `requests.exceptions.ConnectionError("secret text")` → `Error: network error: ConnectionError`
  (exception text not included).
- `requests.exceptions.Timeout` → `Error: network error: Timeout`.
- `RetryError` that is not a rate limit → `Error: network error: RetryError`. Build
  it with `make_retry_error(502)` from `tests.github_operations.conftest`: a
  `RetryError` wrapping a `MaxRetryError` whose reason names the 5xx status, as the
  existing `_retry_error_status` tests do. A bare `RetryError()` has no status and
  `format_rate_limit_error` treats it as rate-limit-like.
- Rate-limit `GithubException` (403 with rate-limit headers/message, as built in
  existing rate-limit tests) → same text as `tool_error(exc)`.
- `RuntimeError("Failed to get repository (tried https://api.github.com): network error: ConnectionError")` →
  `Error: Failed to get repository (tried https://api.github.com): network error: ConnectionError`.
- `RuntimeError("boom")` → `Error: boom`.
- `IssueIdentityMismatchError("Issue #72 was transferred ...")` → `Error: Issue #72 was transferred ...`.
- The manager's `_get_repository` is never called.
