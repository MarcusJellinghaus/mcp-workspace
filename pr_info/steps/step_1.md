# Step 1 — `update_branch` with `UpdateBranchResult` (one commit)

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` (issue #490).
> Work test-first: write the tests in this step, see them fail, then implement until they
> pass. Keep the change minimal; do not change `merge_pull_request` or any other existing
> source method. Run the project's required checks, format, and make exactly one commit.

## Precondition

`src/mcp_workspace/github_operations/pr_merge_mixin.py` defines `PRMergeMixin.merge_pull_request`
and `_failed_merge_result`, and `tests/github_operations/test_pr_merge_mixin.py` defines the
`merge_env` fixture inside `TestMergePullRequest`. If either is missing, write one line to
`pr_info/.blocked.txt` and stop.

## 1. Tests first

### WHERE
- `tests/github_operations/test_pr_merge_mixin.py`
- `tests/github_operations/test_package_exports.py`

### WHAT
- Move the `merge_env` fixture out of `TestMergePullRequest` to module level, unchanged apart
  from dropping `self`. Existing tests keep using it by name.
- New class `TestUpdateBranch`. Each test sets
  `mock_repo.url = "https://api.github.com/repos/testowner/testrepo"` and configures
  `mock_repo.requester.requestJsonAndCheck` (`return_value=({}, body)` or
  `side_effect=GithubException(status, data, None)`).

| Test | Setup | Asserts |
|------|-------|---------|
| `test_accepted_with_sha` | returns `({}, {"message": "Updating pull request branch."})`; call with `expected_head_sha="abc"` | `outcome == "accepted"`, `status == 202`, `message == "Updating pull request branch."`; `assert_called_once_with("PUT", f"{url}/pulls/123/update-branch", input={"expected_head_sha": "abc"})` |
| `test_accepted_fallback_message_without_sha` | returns `({}, {})`; no SHA | `outcome == "accepted"`, non-empty `message`; called with `input={}` |
| `test_failure_outcomes` (parametrized) | `side_effect=GithubException(status, data, None)` | `outcome`, `status == <status>`, message contains expected text |
| `test_reraised` (parametrized 403, 429) | `side_effect=GithubException(status, {"message": "x"}, None)` | `pytest.raises(GithubException)` |
| `test_invalid_pr_number` | `update_branch(0)` | `outcome == "error"`; `requestJsonAndCheck.assert_not_called()` |

`test_failure_outcomes` parameters `(status, data, outcome, expected_in_message)`:
- `422, {"message": "merge conflict"}, "refused", "merge conflict"`; also assert `"{" not in message`
- `409, {"message": "head moved"}, "refused", "head moved"`
- `422, "plain text", "refused", "plain text"` (non-dict `e.data`)
- `404, {"message": "Not Found"}, "error", "Not Found"`
- `500, {"message": "boom"}, "error", "boom"`

Export test: in `test_merge_result_and_pr_data_exported` add `UpdateBranchResult` to the import
and assert `UpdateBranchResult is not None` and `"UpdateBranchResult" in github_operations.__all__`.

## 2. Implementation

### WHERE
- `src/mcp_workspace/github_operations/pr_types.py`
- `src/mcp_workspace/github_operations/__init__.py`
- `src/mcp_workspace/github_operations/pr_merge_mixin.py`
- `docs/release-notes.md`

### WHAT
```python
# pr_types.py
class UpdateBranchResult(TypedDict):
    """Outcome of an update-branch request (merge of the base into the PR branch)."""

    outcome: Literal["accepted", "refused", "error"]
    message: str  # GitHub's message, or the local failure reason
    status: int | None  # HTTP status when GitHub answered (202, 409, 422, 404, 5xx...)

# pr_merge_mixin.py
def _failed_update_result() -> UpdateBranchResult: ...

class PRMergeMixin:
    @log_function_call
    @_handle_github_errors(default_return=_failed_update_result)
    def update_branch(
        self: PullRequestManager,
        pr_number: int,
        expected_head_sha: str | None = None,
    ) -> UpdateBranchResult: ...
```

### HOW
- `pr_merge_mixin.py`: import `UpdateBranchResult` from `.pr_types` alongside `MergeResult`;
  extend the module and class docstrings to name `update_branch`. Reuse the existing
  decorators and `GithubException` import.
- `__init__.py`: `from .pr_types import MergeResult, PullRequestData, UpdateBranchResult`;
  add `"UpdateBranchResult"` to `__all__` (alphabetical position).
- Docstring of `update_branch`: GitHub merges HEAD of the base branch into the PR branch
  (merge only); a 202 means GitHub accepted the request and the merge runs asynchronously,
  so the caller re-reads the PR. Short outcome list; Args / Returns / Raises
  (`GithubException` for 401 / 403 / 429).

### ALGORITHM
```
if not self._validate_pr_number(pr_number) or (repo := self._get_repository()) is None:
    return _failed_update_result()      # two separate guards, like merge_pull_request
body = {} if expected_head_sha is None else {"expected_head_sha": expected_head_sha}
try: _, data = repo.requester.requestJsonAndCheck("PUT", f"{repo.url}/pulls/{pr_number}/update-branch", input=body)
except GithubException as e:
    if e.status in (401, 403, 429): raise
    text = e.data.get("message", str(e.data)) if isinstance(e.data, dict) else str(e.data)
    return refused "Update refused (<status>): <text>" if status in (409, 422) else error "Update error (<status>): <text>"
msg = data.get("message") if isinstance(data, dict) else None
return {"outcome": "accepted", "message": msg or "Update branch request accepted.", "status": 202}
```

### DATA
- `_failed_update_result()` → `{"outcome": "error", "message": "", "status": None}` (fresh dict per call).
- Accepted → `{"outcome": "accepted", "message": <GitHub message or fallback>, "status": 202}`.
- Refused → `{"outcome": "refused", "message": "Update refused (422): <text>", "status": 422}`.
- Error → `{"outcome": "error", "message": "Update error (404): <text>", "status": 404}`.

### Release note
At the top of `docs/release-notes.md`, a section
`## Next minor release — PullRequestManager.update_branch (#490)` with three bullets:
- `PullRequestManager.update_branch(pr_number, expected_head_sha=None) -> UpdateBranchResult`
  merges the base into a PR branch (REST update-branch, merge only); `UpdateBranchResult`
  (`outcome` `accepted` / `refused` / `error`, `message`, `status`) is exported from
  `mcp_workspace.github_operations`.
- 409 / 422 → `refused` with GitHub's message; 404, 5xx, network → `error`; 401 / 403 / 429 raise.
- `accepted` means GitHub took the request; the merge runs asynchronously — re-read the PR.

### Vulture
If vulture flags an `UpdateBranchResult` field, add it to `vulture_whitelist.py` under a
`# UpdateBranchResult TypedDict field - accessed via subscript` comment; otherwise leave the
file unchanged.

## Done when
- All tests above pass along with the unit suite; required checks pass.
- `mcp__mcp-tools-py__run_vulture_check` is clean (whitelist per the Vulture section above if
  it flags an `UpdateBranchResult` field).
- One commit containing the source, test, release-note (and, if needed, whitelist) changes.
