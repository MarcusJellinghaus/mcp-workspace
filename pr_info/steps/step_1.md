# Step 1: cache, session and additional issue reads

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_1.md`. Implement step 1
> only, tests first. Keep the change minimal. Run the project's checks and leave
> them green. One commit.

## WHERE

`src/mcp_workspace/github_operations/issues/cache.py`

## WHAT

Signatures unchanged:

- `_fetch_additional_issues(...) -> set[str]`
- `_put_back_session_issues(...) -> set[str]`

## HOW

Replace `issue_manager.get_issue(n)` with `issue_manager.find_issue(n)` in both.
The existing `except` blocks and `to_rate_limit_error` handling stay.
Replace the `number == 0` wording in docstrings with "missing (`None`)".
The file has 736 of 750 lines: add as few lines as possible.

## ALGORITHM

```
_put_back_session_issues:   issue = find_issue(n)
    if issue is None: logger.info("... no longer exists ..."); continue   # dropped

_fetch_additional_issues:   issue = find_issue(n)
    if issue is None: logger.debug("... not found, keeping any cached copy"); continue
    store, stamp, add to fetched
```

## DATA

Both still return the set of keys stored by the call.

## TESTS

Write first, through a real `IssueManager` over a mocked repository (stub
`_list_issues_no_error_handling` where the full refresh needs it):

- Full refresh: 500 on the re-check keeps the cached copy and old stamp, WARNING.
  This replaces the mock in `test_full_refresh_recheck_failure_keeps_cached_copy`,
  which hid the bug. A 404 drops the entry, nothing at WARNING or above.
- Additional fetch: 500 and 404 both keep the cached copy and old stamp;
  500 logs a WARNING, 404 nothing at WARNING or above.
- Parametrize missing/failed and assert the ERROR count (missing: 0, 500: 1).

Then switch the existing mocks that go through these two functions in
`test_cache_additional*.py`, `test_cache_full_refresh.py`,
`test_cache_rate_limit.py`, `test_cache_refresh*.py`,
`test_cache_carry_over.py`, `test_cache_locked_merge.py`, `test_cache_links*.py`:
`get_issue` → `find_issue`, `_issue(0)` → `None`.

Shared helpers that also serve the re-read path (`_manager` in
`test_cache_locked_merge.py`, the serve helpers in `test_cache_links.py` and
`_sub_issue_cache_helpers.py`) must set **both** `find_issue` and `get_issue`
until step 2.

Slow or integration tests: none.
