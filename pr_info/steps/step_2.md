# Step 2 — List loop: raw-payload PR detection and the `blocked` filter

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_2.md`).
> Implement step 2 only, test first. Step 1 is done (`dependency_summary` exists in `issues/types.py`).
> Run pylint, pytest (`-n auto`), mypy and lint-imports; all must pass. Produce exactly one commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/manager.py`
- Tests: new `tests/github_operations/issues/test_manager_dependencies.py`; update `tests/github_operations/issues/test_manager.py`.

## WHAT

```python
def _list_issues_no_error_handling(self, state="open", include_pull_requests=False,
    since=None, labels=None, assignee=None, max_results=None,
    blocked: bool | None = None) -> list[IssueData]: ...

def list_issues(self, ..., max_results=None, blocked: bool | None = None) -> list[IssueData]: ...
```

`list_issues` passes `blocked` through. Default stays `None` (the cache refresh calls the private method).

## HOW

- Import `dependency_summary` from `.types`.
- Docstrings: `blocked` filters on **native** dependency links only (`blocked_by_open > 0`), not the `blocked` label; `None`/missing summary counts as unblocked.

## ALGORITHM

```
for issue in issues_iterator:
    if not include_pull_requests and "pull_request" in issue._rawData: continue   # no lazy GET
    if blocked is not None:
        is_blocked = (dependency_summary(issue).blocked_by_open or 0) > 0
        if is_blocked != blocked: continue                     # before issue_to_data / trust lookup
    data = issue_to_data(issue); parse base branch; append; break at max_results
```

## DATA

Unchanged return type: `list[IssueData]`.

## Tests

`test_manager.py`: the list-loop tests that mark PRs with `.pull_request = MagicMock()` move to
`_rawData = {"pull_request": {...}}` (lines ~338, ~414, ~631). Leave `.pull_request = None` lines as they are
(harmless) unless a test fails. Do not touch labels-mixin / sub-issues-mixin tests.

`test_manager_dependencies.py`:
- Request count: `repo.get_issues` returns real `Issue(requester, {}, attrs)` objects (full issue attrs, no
  `pull_request` key, one with a `pull_request` key); after `list_issues()` the mock requester's
  `requestJsonAndCheck` was never called; the PR is skipped.
- `blocked=True` returns only issues with `blocked_by > 0`; `blocked=False` returns the rest, including issues
  with a `null` / missing summary and issues whose blockers are all closed (`blocked_by == 0`, `total_blocked_by > 0`).
- Filter is applied before the cap: with `max_results=2` and blocked issues interleaved, two matching issues return.
- Filtered-out issues never reach `_parse_base_branch_fields` (patch it and assert the call count).
- `list_issues(blocked=True)` forwards to `_list_issues_no_error_handling`.
