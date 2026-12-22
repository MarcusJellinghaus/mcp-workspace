# Step 5 — Update an existing cache entry after a view (`update_cached_issue`)

Read `pr_info/steps/summary.md` first (end of section "4. `github_issue_view`").

## LLM prompt

> Implement step 5 of `pr_info/steps/summary.md` as described in
> `pr_info/steps/step_5.md`. Tests first, then code. Add the cache functions only;
> no tool calls them yet. Tests must use the `cache_dir` fixture (only under
> `tests/github_operations/`), never the real cache. One commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/cache_links.py`
- `tests/github_operations/issues/test_cache_view_update.py` (new)

## WHAT

```python
def read_cached_issues(repo_identifier: RepoIdentifier) -> dict[str, IssueData]:
    """The cached entries as on disk now; the baseline read before the GitHub load."""

def update_cached_issue(
    repo_identifier: RepoIdentifier, issue: IssueData, loaded: Mapping[str, IssueData]
) -> bool:
    """Write a freshly read issue over its existing entry; never raises.

    Skipped when the entry is missing or its updated_at is newer than the
    issue's. Keeps the cached parent and link lists; stamps cached_at; never
    touches last_checked or the other poll stamps.
    """
```

## HOW

- `read_cached_issues` = `_load_cache_file(_get_cache_file_path(repo_identifier))["issues"]`.
- `update_cached_issue` runs one locked read-modify-write with the same
  `run_locked`, `_load_cache_file` and `_save_cache_file` that
  `merge_into_cache_file` uses (`_cache_io.py`). `merge_into_cache_file` is not
  used: it cannot skip a missing or newer entry and would re-insert removed ones.
- Link fields: `carry_over_links(issue, disk_entry)`; parent:
  `keep_cached_parents({key: entry}, {key: disk_entry.get("parent")})[key]`
  (the poll compares old and new parent to notice moved sub-issues).
- Labels: when the disk entry differs from `loaded[key]` (another process wrote
  it since the baseline), the disk labels win — the rule of `merge_into_cache_file`.
- Timestamps compared with `_cache_io._parsed_timestamp`; an unparseable one on
  either side skips the write.
- Every exception (lock, I/O, parse) → `logger.debug(..., exc_info=True)`, return False.

## ALGORITHM

```
def update():
    on_disk = _load_cache_file(path); disk = on_disk["issues"].get(key)
    if disk is None or not _not_newer(disk["updated_at"], issue["updated_at"]): return False
    entry = keep_cached_parents({key: carry_over_links(issue, disk)}, {key: disk.get("parent")})[key]
    if disk != loaded.get(key): entry = {**entry, "labels": disk.get("labels", [])}
    on_disk["issues"][key] = entry; on_disk.setdefault("cached_at", {})[key] = format_for_cache(now_utc())
    return _save_cache_file(path, on_disk)
```

## DATA

Returns True when saved, False when skipped or failed. The cache file schema is
unchanged.

## TESTS (write first)

`tests/github_operations/issues/test_cache_view_update.py` (uses the `cache_dir`
autouse fixture and `sample_cache_data` / `sample_issue` from
`tests/github_operations/conftest.py`):
- existing older entry → overwritten with the new title/body; `cached_at[key]`
  stamped; `last_checked`, `last_full_refresh`, `updates_covered_through`,
  `version` unchanged.
- missing entry → file unchanged, returns False (no re-insert).
- disk entry newer than the loaded issue → unchanged, False.
- cached `parent`, `blocked_by`, `sub_issues`, `*_listed` kept even when the
  loaded issue has a different `parent`.
- disk entry changed since the baseline → disk labels win.
- lock failure / unreadable file → returns False, no exception.
- `read_cached_issues` on a missing file → `{}`.

Slow / integration tests exercising this step: none.
