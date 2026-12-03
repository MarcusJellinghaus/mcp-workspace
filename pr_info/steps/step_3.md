# Step 3 — `IssueManager.list_dependencies`

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_3.md`).
> Implement step 3 only, test first. Steps 1–2 are done.
> Run pylint, pytest (`-n auto`), mypy and lint-imports; all must pass. Produce exactly one commit.

## WHERE

- `src/mcp_workspace/github_operations/base_manager.py` — extract helper.
- `src/mcp_workspace/github_operations/issues/manager.py` — new method.
- Tests: extend `tests/github_operations/issues/test_manager_dependencies.py`; add a helper test in `tests/github_operations/test_base_manager.py`.

## WHAT

```python
# base_manager.py (module level)
def repo_full_name_from_api_url(url: str) -> str:
    """Return "owner/repo" from an API URL such as .../repos/owner/repo."""

# manager.py, method on IssueManager
@log_function_call
def list_dependencies(self, repo_full_name: str, number: int,
                      kind: DependencyKind) -> list[DependencyRef]: ...
```

## HOW

- `_get_issue_checked` uses `repo_full_name_from_api_url(issue.repository_url)` instead of its inline split (behaviour unchanged).
- `list_dependencies` is **not** wrapped in `@_handle_github_errors`: errors propagate (callers catch them).
- Imports in `manager.py`: `from github.PaginatedList import PaginatedList`, `DependencyKind`, `DependencyRef` from `.types`, the helper from `..base_manager`.
- Uses the public `self._github_client.requester`; the issue itself is never fetched.

## ALGORITHM

```
validate_issue_number(number)
if kind not in ("blocked_by", "blocking"): raise ValueError(...)
url = f"/repos/{repo_full_name}/issues/{number}/dependencies/{kind}"
items = PaginatedList(Issue, self._github_client.requester, url, {"per_page": 50})
return [DependencyRef(repo_full_name_from_api_url(i.repository_url), i.number, i.state) for i in items]
```

## DATA

`list[DependencyRef]` — `(repo_full_name, number, state)` per link, API order, everything the token can read.

## Tests

- Helper: `".../repos/Owner/Repo"` and with trailing slash → `"Owner/Repo"`.
- `list_dependencies` with a mock requester whose `requestJsonAndCheck` returns `({}, [issue payloads])`:
  one request, URL ends with `/repos/o/r/issues/5/dependencies/blocked_by`, params carry `per_page=50`;
  result holds repo from `repository_url` (cross-repo item keeps its own repo), number and state; no further request.
- Invalid `kind` → `ValueError`; invalid number → `ValueError`.
- A `GithubException` from the requester propagates.
