# Step 2 — `IssueReadsMixin` with the sub-issue listing

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md` exactly. TDD: write the tests first, then the code. Use the MCP tools (see `.claude/CLAUDE.md`). Run pylint, pytest (`-n auto`) and mypy until all pass, then format. This step is one commit.

## WHERE

- New `src/mcp_workspace/github_operations/issues/issue_reads_mixin.py`
- `src/mcp_workspace/github_operations/issues/manager.py`
- New `tests/github_operations/issues/test_manager_issue_reads.py`

## WHAT

```python
def _issue_refs(manager: BaseGitHubManager, url: str, per_page: int) -> list[DependencyRef]:
    """GET a list of issues at url (one PaginatedList) and return their refs."""

class IssueReadsMixin:
    @log_function_call
    def list_sub_issue_refs(
        self: BaseGitHubManager, repo_full_name: str, number: int
    ) -> list[DependencyRef]: ...
```

## HOW

- Move the `PaginatedList` → `DependencyRef` comprehension out of `IssueManager.list_dependencies` into `_issue_refs`. `list_dependencies` keeps its validation and calls `_issue_refs(self, url, 50)`. Its behaviour and tests are unchanged.
- `list_sub_issue_refs`:
  - `validate_issue_number(number)`;
  - URL `/repos/{repo_full_name}/issues/{number}/sub_issues`;
  - `_issue_refs(self, url, 100)`.
- Not wrapped in `_handle_github_errors`: errors propagate and the cache decides.
- Never GETs the parent, and the repo may differ from the manager's.
- Module docstring: mixin for the raising reads the issue cache needs. A comment notes it is not `list_sub_issues`, which GETs the parent first and uses PyGithub's default pagination; GitHub caps sub-issues at 100 per parent, so one page.
- `manager.py`: import `IssueReadsMixin` and add it to the `IssueManager` bases (before `BaseGitHubManager`). Remove the now-unused imports (`PaginatedList`, `repo_full_name_from_api_url`) if nothing else in `manager.py` uses them.

## ALGORITHM

```
_issue_refs(manager, url, per_page):
    items = PaginatedList(Issue, manager._github_client.requester, url, {"per_page": per_page})
    return [DependencyRef(repo_full_name_from_api_url(i.repository_url), i.number, i.state) for i in items]
```

## DATA

`list[DependencyRef]` in API order. Cross-repo children keep their own repo.

## Tests (write first) — `test_manager_issue_reads.py`

Model on `TestListDependencies` in `test_manager_dependencies.py`: `mock_issue_manager` fixture, a `_with_requester` helper (copy it locally), `requester.requestJsonAndCheck.return_value = ({}, [payloads])`.
- Returns refs from one request, including a cross-repo child (`repository_url` of another repo).
- Requested URL ends with `/repos/o/r/issues/5/sub_issues`, with `per_page` 100 in the params.
- Invalid number → `ValueError`, no request.
- `GithubException` propagates.
- Empty list → `[]`.

Suggested commit message: `feat(issues): add IssueReadsMixin with sub-issue ref listing`
