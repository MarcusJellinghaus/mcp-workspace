# Step 2: cache, re-read of cached issues

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_2.md`. Implement step 2
> only, tests first. Keep the change minimal. Run the project's checks and leave
> them green. One commit.

## WHERE

`src/mcp_workspace/github_operations/issues/cache_dependencies.py`

## WHAT

`_reread_keys(issue_manager, cache_data, keys, now) -> set[str]` (unchanged
signature).

## HOW

Use `issue_manager.find_issue(int(key))`. Keep both `except` blocks, the
`IssueIdentityMismatchError` one first. Delete the `number == 0` branch and its
WARNING. Update the docstring: a missing issue is dropped like a transferred one.

## ALGORITHM

```
issue = find_issue(int(key))          # inside the existing try
if issue is None:
    logger.info("Issue #key dropped from cache: not found")
    issues.pop(key, None); cached_at.pop(key, None); continue
store, stamp, add to stored
```

## DATA

Returns the keys whose re-read issue was stored; dropped keys are not in it.

## TESTS

In `test_cache_dependencies.py`:

- Reverse `test_number_zero_keeps_entry`: a missing issue is dropped (entry and
  `cached_at`), logged at INFO.
- One parametrized test through a real `IssueManager`: 404 drops the entry with
  nothing at WARNING or above; 500 keeps entry and old stamp, one ERROR and a
  WARNING.

Switch the remaining re-read mocks (`test_cache_dependencies.py`,
`test_cache_newly_blocked.py`, `test_cache_links*.py`, and any others found by
searching the cache tests for `get_issue`), and remove the `get_issue` lines the
shared helpers kept in step 1. PyGithub `_repository.get_issue` mocks stay.

Slow or integration tests: none.
