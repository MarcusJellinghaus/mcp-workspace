# Step 1 — `search_blocked_numbers` returns numbers plus a completeness flag

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_1.md`)
only. Test first: update the tests below, see them fail, then change the code. Re-read
behaviour stays exactly as today in this step — only the return shape of
`search_blocked_numbers` changes and its callers/stubs follow. One commit for the step.

## WHERE

- `src/mcp_workspace/github_operations/issues/cache_dependencies.py`
- Tests: `tests/github_operations/issues/conftest.py`,
  `tests/github_operations/issues/test_cache_newly_blocked.py`,
  `tests/github_operations/issues/test_cache_links.py`,
  `tests/github_operations/issues/test_cache_links_sub_issues.py`,
  `tests/github_operations/issues/test_cache_refresh_issue.py`

## WHAT

```python
class BlockedSearch(NamedTuple):
    """Result of the is:blocked search.

    ``complete`` is False when the search failed, returned more than one page,
    or GitHub reported ``incomplete_results``: a number missing from
    ``numbers`` then proves nothing.
    """

    numbers: list[int]
    complete: bool


def search_blocked_numbers(
    issue_manager: "IssueManager", repo_identifier: RepoIdentifier
) -> BlockedSearch: ...
```

## HOW

- `from typing import NamedTuple` (next to the existing `TYPE_CHECKING` import).
- `reread_newly_blocked_issues` iterates `search_blocked_numbers(...).numbers` instead of
  the list. Nothing else changes in this step (the failure warning text changes in step 2).
- Update the `search_blocked_numbers` docstring: a failure, including a search rate
  limit, returns `BlockedSearch([], False)`; a page with more than 100 results or
  `incomplete_results: true` returns the listed numbers with `complete=False`. The
  Returns section describes the `BlockedSearch` result: `numbers` (issue numbers in
  this repository, pull requests excluded) and `complete` (False means a number
  missing from `numbers` proves nothing).

## ALGORITHM

```
try: items = first page (as today); total = results.totalCount
     incomplete = results.incomplete_results is True   # read after iterating: no extra request
except: log warning (as today); return BlockedSearch([], False)
complete = total <= _SEARCH_LIMIT and not incomplete
if not complete: log one warning naming total and incomplete flag
return BlockedSearch(filtered numbers (as today), complete)
```

`is True` (not truthiness): PyGithub returns `None` when the key is absent, and the
`MagicMock` search stub in `test_cache_locked_merge.py` must keep reading as complete.

## DATA

`BlockedSearch(numbers=[...], complete=True|False)`; failure → `BlockedSearch([], False)`.

## TESTS

- `conftest.py`: autouse `_no_blocked_search` stub returns `BlockedSearch([], True)`
  ("complete, nothing blocked"); import `BlockedSearch` from `cache_dependencies`.
- `test_cache_newly_blocked.py`:
  - `_Results` gains an `incomplete` argument (default `False`) and an
    `incomplete_results` property that, like `totalCount`, asserts it is read only after
    iterating.
  - `TestSearchBlockedNumbers`: expected values become `BlockedSearch([7], True)`,
    `BlockedSearch([1, 4], True)`; more-than-100 → `complete is False` and the warning
    still names `150`; server error and both rate-limit cases → `BlockedSearch([], False)`
    with the existing warning substrings (`search failed`, `search rate limit`).
  - New: `incomplete_results=True` with 1 item → `BlockedSearch([7], False)` and a warning.
  - Stubs in `TestNewlyBlockedThroughCache` (`Mock(return_value=BlockedSearch([7], True))`)
    and `TestRereadNewlyBlockedIssues` (`BlockedSearch([7, 8, 7], True)`,
    `BlockedSearch([7], True)`).
- `test_cache_links.py` (`[7]`), `test_cache_links_sub_issues.py` (`[2]`),
  `test_cache_refresh_issue.py` (`[]`): stubs return `BlockedSearch([...], True)`.
- `test_cache_locked_merge.py`: unchanged (uses the real function; must still pass).
- Slow / integration tests: none.
