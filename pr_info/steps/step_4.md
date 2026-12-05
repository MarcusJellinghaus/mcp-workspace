# Step 4 — `merge_into_cache_file` replaces `_save_fetched_issues`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_4.md` exactly. TDD: write the tests first, then the code. Use the MCP tools (see `.claude/CLAUDE.md`). Run pylint, pytest (`-n auto`) and mypy until all pass, then format. This step is one commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/_cache_io.py`
- `src/mcp_workspace/github_operations/issues/cache.py`
- `tests/github_operations/issues/test_cache_io.py`

## WHAT

```python
def merge_into_cache_file(
    cache_file_path: Path,
    issues: Mapping[str, IssueData | None],
    cached_at: Mapping[str, str],
) -> bool:
    """Reload the cache file, merge entries and stamps, save.

    The single write point for partial cache updates (MW2 adds its lock here).
    """
```

## HOW

- Generalises `cache._save_fetched_issues`. Delete that function and call the new helper at both call sites in `get_all_cached_issues` (duplicate-protection return, stale-cache fallback).
- The path is a parameter: `cache.py` passes `_get_cache_file_path(repo_identifier)` from its own namespace, which the cache tests patch.
- Add it to `_cache_io.__all__`.
- Call sites build the mappings from the fetched keys:
  ```python
  merge_into_cache_file(
      _get_cache_file_path(repo_identifier),
      {k: cache_data["issues"][k] for k in fetched_keys},
      {k: cache_data["cached_at"][k] for k in fetched_keys},
  )
  ```
- Keep the docstring rules of the old helper: never touches `last_checked`, `updates_covered_through`, `last_full_refresh` or `version`.

## ALGORITHM

```
if not issues and not cached_at: return False          # nothing to write, no file I/O
on_disk = _load_cache_file(cache_file_path); stamps = on_disk.setdefault("cached_at", {})
for key, issue in issues.items():
    if issue is None: on_disk["issues"].pop(key, None); stamps.pop(key, None)
    else: on_disk["issues"][key] = issue
stamps.update(cached_at)
return _save_cache_file(cache_file_path, on_disk)
```

## DATA

- `issues[key] = None` drops that entry and its stamp.
- An entry given without a stamp keeps the stamp already on disk (needed for parent re-lists in step 8).
- Returns `_save_cache_file`'s result (`False` for a no-op).

## Tests (write first) — `test_cache_io.py`

- Merges into a file another process changed: on-disk entries not named survive, and the metadata (`last_checked`, `updates_covered_through`, `last_full_refresh`, `version`) is unchanged.
- An entry with a stamp is written and stamped.
- An entry without a stamp keeps its on-disk stamp.
- `None` drops the entry and its stamp.
- Empty mappings: no file is written (the file's mtime or content is unchanged; a missing file is not created).
- The existing `get_all_cached_issues` tests for duplicate protection and the stale fallback keep passing unchanged.

Suggested commit message: `refactor(issues): generalise the partial cache save into merge_into_cache_file`
