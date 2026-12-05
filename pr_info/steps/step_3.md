# Step 3 — Raising single-issue read `_get_issue_no_error_handling`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_3.md` exactly. TDD: write the tests first, then the code. Use the MCP tools (see `.claude/CLAUDE.md`). Run pylint, pytest (`-n auto`) and mypy until all pass, then format. This step is one commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/issue_reads_mixin.py`
- `tests/github_operations/issues/test_manager_issue_reads.py`

## WHAT

```python
class IssueReadsMixin:
    def _get_issue_no_error_handling(self: "IssueManager", issue_number: int) -> IssueData:
        """Read one issue; raises instead of returning an empty IssueData."""
```

## HOW

- Style of `_list_issues_no_error_handling`: no `_handle_github_errors` and no `@log_function_call`. `get_issue` doesn't fit: its decorator turns 404 / 410 / 5xx / network errors alike into an empty `IssueData`.
- `self` is typed as `IssueManager` under `TYPE_CHECKING` (as in `dependencies_mixin.py`).
- Import `_parse_base_branch_fields` inside the method (`# pylint: disable-next=import-outside-toplevel`, comment: import cycle; tests patch `manager._parse_base_branch_fields`).
- Look the allowlist up via the module, `functools.cache(config.get_trusted_commenters)`, exactly as `get_issue` does.
- The PR check reads `github_issue._rawData` (`issue_to_data` drops `pull_request`; the attribute may lazy-GET).

## ALGORITHM

```
validate_issue_number(issue_number)
repo = self._get_repository(); if repo is None: raise RuntimeError("Failed to get repository")
gi = self._get_issue_checked(repo, issue_number)        # IssueIdentityMismatchError first
if gi._rawData.get("pull_request"): raise ValueError(f"#{issue_number} is a pull request, not an issue")
data = issue_to_data(gi)
data["base_branch"], data["base_branch_error"] = _parse_base_branch_fields(self, repo, gi, allowlist)
return data
```

## DATA

`IssueData` with `base_branch` / `base_branch_error` and the step-1 payload fields.

Raises:
- `GithubException` (404 / 410 / 5xx), network errors and raw rate limits, unchanged;
- `RuntimeError` for a `None` repository;
- `IssueIdentityMismatchError` for a transfer (a `ValueError` subclass, raised before the PR check);
- `ValueError` for a pull request or an invalid number.

## Tests (write first) — append to `test_manager_issue_reads.py`

Use `mock_issue_manager` and `make_mock_issue` from `tests/github_operations/_issue_test_helpers.py`, with `_rawData` set to a dict.
- Success returns `IssueData` with `base_branch` from a trusted body (patch `manager._parse_base_branch_fields` via its module path, as `test_manager_dependencies.py` does, or use a body without a section).
- `repo.get_issue` raising `GithubException(404)`, `GithubException(410)`, `GithubException(502)` and `ConnectionError` → each propagates unchanged (`get_issue` would return an empty issue for them).
- `_get_repository` returning `None` → `RuntimeError`.
- Raw payload with `pull_request` → `ValueError`, not `IssueIdentityMismatchError`.
- Transferred issue (`repository_url` of another repo) → `IssueIdentityMismatchError`.
- Invalid number → `ValueError`, no API call.

Suggested commit message: `feat(issues): add raising single-issue read for the cache`
