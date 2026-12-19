# Step 1 — `_require_repository()` carries the repository failure reason

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` only.
> Write the tests first, then the code. Run the project's checks; all must pass.
> Make exactly one commit for this step.

## Goal

A repository lookup that fails raises a `RuntimeError` naming the reason stored in
`_last_repository_error`, instead of returning `None` silently. First user:
`IssueManager._list_issues_no_error_handling`.

## WHERE

- `src/mcp_workspace/github_operations/base_manager.py` — `BaseGitHubManager`
- `src/mcp_workspace/github_operations/issues/manager.py` — `_list_issues_no_error_handling`
- Tests (new): `tests/github_operations/issues/test_raising_reads.py`

## WHAT

```python
# BaseGitHubManager
def _require_repository(self) -> Repository:
    """Return the repository, or raise with the reason the lookup failed.

    Raises:
        RuntimeError: If the repository cannot be accessed. The message is
            "Failed to get repository: <reason>", or "Failed to get repository"
            when no reason was recorded.
    """
```

Rate-limit errors keep propagating from `_get_repository` unchanged.

## HOW

- Place the method directly after `_get_repository` in `BaseGitHubManager`.
- In `_list_issues_no_error_handling` replace
  ```python
  repo = self._get_repository()
  if repo is None:
      raise RuntimeError("Failed to get repository")
  ```
  with `repo = self._require_repository()`. Update its `Raises:` docstring to say the
  message carries the reason.
- `list_issues` stays as is: its decorator still turns the `RuntimeError` into `[]`.

## ALGORITHM

```
repo = self._get_repository()
if repo is None:
    reason = self._last_repository_error
    raise RuntimeError(f"Failed to get repository: {reason}" if reason else "Failed to get repository")
return repo
```

## DATA

Returns a PyGithub `Repository`. The message always starts with
`"Failed to get repository"`, so the existing
`pytest.raises(RuntimeError, match="Failed to get repository")` tests keep passing.

## Tests (write first) — `tests/github_operations/issues/test_raising_reads.py`

Use the `mock_issue_manager` fixture (real `IssueManager`, mocked repository).

- `_require_repository` returns `manager._repository` when it is set.
- With `_get_repository` patched to return `None` and
  `_last_repository_error = "network error: ConnectionError"` →
  `RuntimeError` with message `"Failed to get repository: network error: ConnectionError"`.
- With `_get_repository` → `None` and no stored reason → message
  `"Failed to get repository"`.
- A rate-limit `GithubException` raised by `_get_repository` propagates unchanged.
- `_list_issues_no_error_handling()` with `_get_repository` → `None` and a stored
  reason raises `RuntimeError` whose message contains the reason.
- `list_issues()` in the same situation still returns `[]`.
