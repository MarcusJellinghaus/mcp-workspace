# Step 10 — Cache schema version 2 forces one full refresh

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_10.md`).
> Implement step 10 only, test first.
> Run pylint, pytest (`-n auto`), mypy and lint-imports; all must pass. Produce exactly one commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/cache.py`
- Tests: new schema-version cases in `tests/github_operations/issues/test_cache_full_refresh.py` (they test `cache.py`'s `get_all_cached_issues`); fixture updates in
  `tests/github_operations/conftest.py` (`sample_cache_data`), `tests/github_operations/issues/test_cache_full_refresh.py`,
  `tests/github_operations/issues/test_cache_refresh.py` and any other cache data built for an incremental refresh.

## WHAT

```python
CACHE_SCHEMA_VERSION: int = 2
```

No new function, no signature change.

## HOW

- In `get_all_cached_issues`, right after `last_full_refresh` is parsed: if the stored version is outdated, set `last_full_refresh = None`. Both `_is_full_refresh_due` callers (the pre-check and `_fetch_and_merge_issues`) receive this value, so they agree on a full refresh.
- Replace the comment on `CACHE_SCHEMA_VERSION` ("Not branched on…") with what the version now does: a lower, missing or non-int version gets one full refresh, so every entry gains the current `IssueData` keys. Mention that old installs writing version 1 trigger another full refresh until all are updated.

## ALGORITHM

```
version = cache_data.get("version")
if not isinstance(version, int) or isinstance(version, bool) or version < CACHE_SCHEMA_VERSION:
    last_full_refresh = None
```

## DATA

Saved cache carries `"version": 2`.

## Tests

- Cache stored with version 1 (recent `last_full_refresh`, valid cursor) → `_list_issues_no_error_handling` called with `state="open"` and no `since` (full refresh); saved version 2.
- Missing version and `"version": "2"` → full refresh.
- Version 2 → incremental refresh (`since` passed).
- Add `"version": CACHE_SCHEMA_VERSION` to the existing fixtures/caches that expect an incremental refresh, so their behaviour is unchanged; run the full cache test suite.
