# Step 2 — Public raising reads for an issue and its comments

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md` only.
> Step 1 (`BaseGitHubManager._require_repository`) is already done.
> Write the tests first, then the code. Run the project's checks; all must pass.
> Make exactly one commit for this step.

## Precondition

`BaseGitHubManager._require_repository` exists (step 1). If it does not, write one
line to `pr_info/.blocked.txt` and stop.

## Goal

`get_issue_or_raise` and `get_comments_or_raise` let the original exception through
(404, 410, 5xx, network errors) and raise `RuntimeError` with the reason when the
repository is unreachable. `get_issue` and `get_comments` keep their current
defaults (`number == 0`, `[]`) for existing callers.

## WHERE

- `src/mcp_workspace/github_operations/issues/issue_reads_mixin.py` — `IssueReadsMixin`
- `src/mcp_workspace/github_operations/issues/comments_mixin.py` — `CommentsMixin`
- `src/mcp_workspace/github_operations/issues/manager.py` — `IssueManager.get_issue`
- Tests: `tests/github_operations/issues/test_raising_reads.py` (extend)

## WHAT

```python
# IssueReadsMixin
@log_function_call
def get_issue_or_raise(self: "IssueManager", issue_number: int) -> IssueData:
    """Read one issue; raises instead of returning an empty IssueData.

    Accepts pull request numbers, as get_issue does.

    Raises:
        ValueError: If the number is invalid.
        RuntimeError: If the repository cannot be accessed; the message carries the reason.
        IssueIdentityMismatchError: If GitHub returns another issue (transferred).
        GithubException: From PyGithub, e.g. 404/410 when the issue does not exist.
    """

# CommentsMixin
@log_function_call
def get_comments_or_raise(self: BaseGitHubManager, issue_number: int) -> list[CommentData]:
    """Get all comments on an issue; raises instead of returning [].
    An empty list means the issue has no comments.
    (Raises: same as get_issue_or_raise.)
    """
```

Wrappers (decorators unchanged):

```python
# IssueManager (manager.py)
@log_function_call
@_handle_github_errors(default_return=create_empty_issue_data())
def get_issue(self, issue_number: int) -> IssueData:
    return self.get_issue_or_raise(issue_number)

# CommentsMixin
@log_function_call
@_handle_github_errors(default_return=[])
def get_comments(self: BaseGitHubManager, issue_number: int) -> list[CommentData]:
    return self.get_comments_or_raise(issue_number)  # type: ignore[attr-defined] if mypy needs it
```

## HOW

- Move the current body of `get_issue` into `get_issue_or_raise`; replace the
  `repo is None → return create_empty_issue_data()` branch with
  `repo = self._require_repository()`.
- Look up `_parse_base_branch_fields` the same way `_get_issue_no_error_handling`
  does (function-local `from .manager import _parse_base_branch_fields`, with the
  same pylint disable and the same `# type: ignore[misc]` on the mixin self-type if
  mypy requires it). Tests patch it in `manager`.
- Move the current body of `get_comments` into `get_comments_or_raise`, with
  `repo = self._require_repository()`.
- Keep the `Returns:` / `Raises:` docstrings of `get_issue` and `get_comments` as
  they are; add one sentence naming the raising variant.
- Do not touch `_get_issue_no_error_handling` and do not add `on_error` callbacks
  (the default `IssueData` is a shared object).
- `manager.py` gets shorter; library code goes into the mixins.

## ALGORITHM (get_issue_or_raise)

```
validate_issue_number(issue_number)
repo = self._require_repository()
github_issue = self._get_issue_checked(repo, issue_number)
data = issue_to_data(github_issue)
data["base_branch"], data["base_branch_error"] = _parse_base_branch_fields(self, repo, github_issue, allowlist)
return data
```

## DATA

- `get_issue_or_raise` → `IssueData` (same fields as `get_issue` today).
- `get_comments_or_raise` → `list[CommentData]`; `[]` only when the issue has no comments.

## Tests (write first) — extend `tests/github_operations/issues/test_raising_reads.py`

Use `mock_issue_manager`; configure `manager._repository.get_issue` (see existing
tests in `test_manager.py` / `test_comments_mixin.py` for mock issue helpers).

`get_issue_or_raise`:
- returns the issue data for an existing issue;
- accepts an issue whose raw data has `pull_request` (no `ValueError`);
- `GithubException(404, ...)` from `repo.get_issue` propagates unchanged;
- `requests.exceptions.ConnectionError` propagates unchanged;
- unreachable repository (`_get_repository` → `None`, reason stored) →
  `RuntimeError` containing the reason;
- repository 404 stays a repository error: with `manager._repository = None`,
  `clear_repository_cache()` and `manager._github_client.get_repo` raising
  `GithubException(404, {"message": "Not Found"}, None)`, `get_issue_or_raise`
  raises `RuntimeError` whose message contains `GitHub API error 404`, not a
  `GithubException` (which `github_read_error` would render as
  "Issue #N not found").

`get_comments_or_raise`:
- returns the comments; returns `[]` for an issue without comments;
- `GithubException(500, ...)` from `get_comments()` propagates;
- unreachable repository → `RuntimeError` containing the reason.

Wrappers keep their defaults:
- `get_issue` returns `number == 0` on a 404 and on an unreachable repository;
- `get_comments` returns `[]` on a 500 and on an unreachable repository;
- rate-limit errors still propagate from both wrappers.
