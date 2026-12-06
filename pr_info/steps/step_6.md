# Step 6 — Locked merge in `merge_into_cache_file`

See `pr_info/steps/summary.md`, § 4.

## Goal

`merge_into_cache_file` becomes the single locked merge for the issue cache. It applies
the conflict rule (disk `labels` win for an entry changed on disk since the load), the
link-only rule, and the metadata merge. Its two existing callers,
`_save_fetched_keeping_parents` and `refresh_issue_in_cache`, pass their load-time
snapshot. `get_all_cached_issues` step 6 moves onto it in step 7.

## WHERE

- `src/mcp_workspace/github_operations/issues/types.py`: gains `LINK_FIELDS`
- `src/mcp_workspace/github_operations/issues/cache_links.py`: imports `LINK_FIELDS`;
  `refresh_issue_in_cache` passes `loaded`; docstring
- `src/mcp_workspace/github_operations/issues/_cache_io.py`: `merge_into_cache_file`,
  `_newer`
- `src/mcp_workspace/github_operations/issues/cache.py`: `loaded` snapshot and
  `_save_fetched_keeping_parents(…, loaded)`
- Tests:
  - `tests/github_operations/issues/test_cache_io.py`: existing `TestMergeIntoCacheFile`
    calls get `loaded=`; the file is at 597 lines;
  - create `tests/github_operations/issues/test_cache_merge.py` for the new merge tests;
  - `tests/github_operations/issues/test_cache_refresh_issue.py`;
  - create `tests/github_operations/issues/test_cache_locked_merge.py` for the
    `_save_fetched_keeping_parents` tests;
  - `tests/github_operations/issues/test_cache_carry_over.py`: `LINK_FIELDS` import.

## WHAT

```python
# types.py — cached-only fields an API read never returns; every entry writer keeps them.
LINK_FIELDS: tuple[str, ...] = (
    "blocked_by", "sub_issues", "blocked_by_listed", "sub_issues_listed",
    "sub_issues_relist_pending",
)

# _cache_io.py
def merge_into_cache_file(
    cache_file_path: Path,
    issues: Mapping[str, IssueData | None],
    cached_at: Mapping[str, str],
    *,
    loaded: Mapping[str, IssueData],
    link_only: Mapping[str, IssueData] | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> bool: ...

def _newer(disk: Any, mine: Any) -> Any:
    """Return the later of two ISO timestamps; a missing or unparseable one loses."""

# cache.py
def _save_fetched_keeping_parents(
    repo_identifier, cache_data, fetched_keys, prev_parents,
    loaded: Mapping[str, IssueData],
) -> None
```

## HOW

- `cache_links.py`: delete its `LINK_FIELDS` definition and add `LINK_FIELDS` to the
  existing `from .types import …`. `_PENDING` stays as it is.
  `test_cache_carry_over.py` imports `LINK_FIELDS` from `...issues.types`, because mypy
  strict has no implicit re-export.
- `_cache_io.py` imports `LINK_FIELDS` from `.types` and `run_locked` from
  `..caching._store`. The reload and save inside the callable use the module's own
  `_load_cache_file` / `_save_cache_file` names, so MW1's patches on
  `_cache_io._load_cache_file` / `_cache_io._save_cache_file`
  (`test_cache_additional_fetch.py`) keep working.
- Empty check: return `False` without I/O when `issues`, `cached_at` and `link_only` are
  all empty and `metadata is None`.
- `metadata` is read only for `last_checked`, `last_full_refresh`,
  `updates_covered_through` and `version`. Step 7 passes `cache_data` itself.
- Without `metadata`, the metadata on disk is never touched, as today. Bumping
  `last_checked` would extend duplicate protection.
- Docstring: describe the lock, the per-key rules, the stamp rules, the metadata rule,
  and the lock-failure result (`False`, warning, nothing written).
- `get_all_cached_issues`: `loaded = dict(cache_data["issues"])` right after
  `_load_cache_file` (comment: conflict baseline; entries are replaced, never mutated).
  Pass it to both `_save_fetched_keeping_parents` calls (duplicate-protected path and
  API-failure path).
- `refresh_issue_in_cache`: all three `merge_into_cache_file` calls pass `loaded=cached`.
  The docstring drops "Until MW2's lock lands, a poll running at the same time can
  overwrite this write." and says instead: the write runs under the cache lock; a label
  another process wrote since the load wins (own entry and parents); a lock failure
  returns the entry unsaved.

## ALGORITHM (callable run by `run_locked`)

```
disk = _load_cache_file(path); on = disk["issues"]; stamps = disk.setdefault("cached_at", {})
for k, e in issues.items():
    if e is None: on.pop(k, None); stamps.pop(k, None); continue
    on[k] = {**e, "labels": on[k].get("labels", [])} if k in on and on[k] != loaded.get(k) else e
for k, e in (link_only or {}).items():
    if k in on: on[k] = {**{f: v for f, v in on[k].items() if f not in LINK_FIELDS}, **{f: e[f] for f in LINK_FIELDS if f in e}}
stamps.update(cached_at)
if metadata is not None: merge the four fields (last_checked/last_full_refresh via _newer; others from metadata)
return _save_cache_file(path, disk)
```

## DATA

- Returns `True` when saved. Returns `False` when the mappings are empty, the save
  failed, or the lock failed (warning from `run_locked`).
- Entries stay plain dicts, cast to `IssueData` for mypy.

## Tests first

`tests/github_operations/issues/test_cache_merge.py` (new; disk written as in
`TestMergeIntoCacheFile._write_on_disk`):

1. Conflict:
   - disk entry differs from `loaded` → saved = this call's entry with the disk `labels`;
   - disk entry equals `loaded` → this call's `labels`;
   - key absent from `loaded` but on disk → disk `labels`;
   - key on neither side → this call's entry.
2. Removed (`None`) → entry and stamp dropped. Keys not named → disk entry and stamp kept.
3. Link-only:
   - non-link fields (`title`, `labels`) come from disk;
   - a `LINK_FIELDS` field present in this call's entry is set;
   - one absent from this call's entry is deleted from the disk entry;
   - a key missing on disk is not added;
   - the `cached_at` stamp stays as on disk.
4. Metadata:
   - a newer disk `last_checked` / `last_full_refresh` is kept;
   - a newer value from this call wins;
   - a disk value that is unparseable or `None` loses;
   - `updates_covered_through` and `version` always come from `metadata`;
   - without `metadata`, all four stay as on disk.
5. Under the lock: patch `_store.cache_lock` with a recording context manager; the
   patched `_cache_io._save_cache_file` saw it held.
6. Lock failure: `_store.cache_lock` with `side_effect=FileLockTimeout("held")` → returns
   `False`, the file is unchanged, and a warning is logged.

`test_cache_io.py::TestMergeIntoCacheFile`: add `loaded=` to the existing calls (the
on-disk issues, so behaviour is unchanged).

`test_cache_refresh_issue.py` (or a new `test_cache_refresh_issue_lock.py` if it would
exceed 750 lines):

7. Another process changes the issue's labels on disk after the load: patch
   `cache_links._load_cache_file` to return the old data while the file holds new labels.
   The saved own entry keeps the disk labels; same for a re-listed parent.
8. Lock failure: returns the entry, raises nothing, the file is unchanged.

`tests/github_operations/issues/test_cache_locked_merge.py` (new; step 7 extends it):
`_save_fetched_keeping_parents` through `get_all_cached_issues` with
`additional_issues=[n]`, issue `n` cached with an expired `cached_at` so step 2 fetches
it. "Another process writes after the load" = the mocked `get_issue` side effect calls
`set_issue_labels_in_cache(repo, n, ["disk-label"])`, then returns the API issue with
labels `["api-label"]`. Two paths, parametrized:
- duplicate-protected: `last_checked` within `DUPLICATE_PROTECTION_SECONDS`;
- API failure: `last_checked` outside it, `_list_issues_no_error_handling` raises
  `RuntimeError`.

Fixture for both paths: the cache holds a recent `last_full_refresh`, an
`updates_covered_through` cursor and `version: 3`. Otherwise `full_refresh_will_run`
is true on the API-failure path and drops cached issue `n` from step 2's `to_fetch`
(`cache.py` step 2), so `get_issue` never runs. Each test asserts that `get_issue` was
called for `n`, so the snapshot check really runs.

9. Label written after the load → the saved entry has `["disk-label"]`, the rest (e.g.
   `title`) from the API issue.
10. Control, no write after the load (the side effect only returns the API issue) → the
    saved entry has `["api-label"]`. This test fails if `issues_snapshot` (or any
    snapshot taken after step 2) is passed as `loaded`: that snapshot already holds the
    fetched entry, so the unchanged disk entry would count as changed.
11. Lock failure: `_store.cache_lock` patched with `side_effect=FileLockTimeout("held")`
    → no exception, returns the in-memory data (incl. the fetched entry), the file is
    unchanged, and a "save skipped" warning is logged.

## Checks

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`,
`run_vulture_check`, `check_file_size(max_lines=750)`; `run_format_code`; commit with all
files above as `paths`.

Commit message: `feat(issues): locked merge with label conflict rule in merge_into_cache_file`

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_6.md`. Implement step 6 only.
> Tests first (new `test_cache_merge.py`, `loaded=` in `TestMergeIntoCacheFile`,
> refresh-issue conflict and lock-failure tests, the `_save_fetched_keeping_parents`
> tests in new `test_cache_locked_merge.py`, the `LINK_FIELDS` import in
> `test_cache_carry_over.py`). Then:
> - move `LINK_FIELDS` to `types.py`;
> - extend `merge_into_cache_file` with keyword-only `loaded`, `link_only` and `metadata`,
>   run under `run_locked`;
> - pass the load-time snapshot from `get_all_cached_issues` through
>   `_save_fetched_keeping_parents`, and `loaded=cached` from `refresh_issue_in_cache`;
> - update the docstrings.
>
> Do not change step 6 of `get_all_cached_issues` yet. Run pylint, pytest (`-n auto`),
> mypy and vulture, check file sizes, format, and make one commit.
