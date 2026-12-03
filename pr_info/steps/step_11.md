# Step 11 — Cache re-read of issues cached as blocked

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_11.md`).
> Implement step 11 only, test first. Steps 1 and 10 are done.
> Run pylint, pytest (`-n auto`), mypy, lint-imports and `check_file_size(max_lines=750)`; all must pass.
> Produce exactly one commit.

## WHERE

- New `src/mcp_workspace/github_operations/issues/cache_dependencies.py` (next to `_cache_io.py` / `cache_labels.py`).
- `src/mcp_workspace/github_operations/issues/cache.py` — one call site.
- Tests: extend `tests/github_operations/issues/test_cache_dependencies.py`.

## WHAT

```python
def reread_blocked_issues(issue_manager: "IssueManager", cache_data: CacheData,
                          skip_keys: set[str], now: datetime) -> None:
    """Re-read open cached issues with an open blocker; updates cache_data in place."""
```

## HOW

- Module docstring: link changes and blocker closes don't move `updated_at`, so the incremental refresh can't see them.
- Call in `get_all_cached_issues`, inside the existing `try`, after step 5b:
  `if not was_full_refresh: reread_blocked_issues(issue_manager, cache_data, set(fresh_dict) | fetched_keys, now)`.
- Re-read through `issue_manager.get_issue(n)` (keeps `base_branch` / `base_branch_error`).
- Never touches `updates_covered_through` (the caller's `new_cursor` comes only from the list).
- Imports: `IssueIdentityMismatchError` from `..base_manager`, `to_rate_limit_error` from `..caching.errors`, `format_for_cache` from `mcp_workspace.utils.timezone_utils`.

## ALGORITHM

```
keys = [k for k, i in cache_data["issues"].items()
        if k not in skip_keys and i.get("state") == "open" and (i.get("blocked_by_open") or 0) > 0]
for key in keys:
    try: issue = issue_manager.get_issue(int(key))
    except IssueIdentityMismatchError: drop issues[key] and cached_at[key]; log info; continue
    except Exception as e: re-raise to_rate_limit_error(e) when set; else log warning, keep entry; continue
    if issue["number"] == 0: log warning, keep entry; continue
    cache_data["issues"][key] = issue; cache_data["cached_at"][key] = format_for_cache(now)
```

## DATA

`None`; `cache_data["issues"]` and `cache_data["cached_at"]` modified in place.

## Tests

- Acceptance: issue cached with `blocked_by_open == 1`, incremental refresh lists nothing, `get_issue` returns the same `updated_at` with `blocked_by_open == 0` → result shows 0, `cached_at` stamped, `updates_covered_through` unchanged.
- Closed result is stored as closed.
- Rate limit from `get_issue` propagates as `GitHubRateLimitError` out of `get_all_cached_issues`.
- `IssueIdentityMismatchError` drops the entry; `number == 0` keeps it; other exception keeps it.
- Skipped: unblocked, closed, issues in the fresh list, additional issues fetched this call.
- No re-read on a full refresh.
