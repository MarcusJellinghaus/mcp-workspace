# Step 7 — `get_all_cached_issues` step 6 through the locked merge

See `pr_info/steps/summary.md`, § 4 and § 5.

## Goal

Step 6 of `get_all_cached_issues` stops overwriting the whole file. It reloads and
merges under the lock through `merge_into_cache_file`, using the fetched, link-only and
removed key sets plus the metadata merge. Label writes and single-issue refreshes made by
other processes during the network phase survive. The return value is unchanged. A lock
failure returns this call's data unsaved and never reaches the API-failure path.

## WHERE

- `src/mcp_workspace/github_operations/issues/cache.py` (stays ≤ 750 lines)
- `docs/release-notes.md`
- Tests:
  - extend `tests/github_operations/issues/test_cache_locked_merge.py` (created in
    step 6);
  - `tests/github_operations/issues/test_cache_rate_limit.py`;
  - `tests/github_operations/issues/test_cache_additional.py`;
  - `tests/github_operations/issues/test_cache_refresh.py`, plus any other cache test
    whose expectation relied on the whole-file overwrite.

## WHAT

No new functions, no signature changes. Inside `get_all_cached_issues`:

```python
before_links = dict(cache_data["issues"])          # just before update_cache_links
...
# Step 6: merge into the file under the cache lock; other processes' writes survive.
issues = cache_data["issues"]
fetched = set(issues) if was_full_refresh else reread_keys & issues.keys()
link_only = {k for k, v in issues.items() if v is not before_links.get(k)} - fetched
removed = issues_snapshot.keys() - issues.keys()
updates: dict[str, IssueData | None] = {k: issues[k] for k in fetched}
updates.update(dict.fromkeys(removed))
if merge_into_cache_file(
    _get_cache_file_path(repo_identifier),
    updates,
    {k: cached_at[k] for k in fetched if k in cached_at},
    loaded=loaded,
    link_only={k: issues[k] for k in link_only},
    metadata=cache_data,
):
    _log_cache_metrics("save", repo_name, total_issues=len(issues))
```

## HOW

- Remove `_save_cache_file` from `cache.py`'s `_cache_io` import (nothing else in
  `cache.py` uses it).
- `loaded` (the snapshot right after `_load_cache_file`) was added in `pr_info/steps/step_6.md`. `reread_keys` already exists at step
  5b3 and is the fetched set of an incremental refresh. On a full refresh the cache was
  cleared, so every remaining key was fetched or put back by `_put_back_session_issues`;
  restored keys count as fetched.
- Keep `cached_at = cache_data.setdefault("cached_at", {})` from step 5c for the stamps.
- `merge_into_cache_file` catches its own lock failure and returns `False`, so the broad
  `except` (API-failure path) is never entered for it.
- Line budget: if `cache.py` exceeds 750 lines, first shorten comments in the touched
  region. If it is still over, move `_log_stale_cache_entries` (pure logging) to
  `_cache_io.py` and import it.
- `docs/release-notes.md`:
  - add a section `## Next minor release — cache file lock (#451)`:
    - new public `mcp_workspace.utils.file_lock` (`file_lock(path, timeout)`,
      `FileLockTimeout`, primitive);
    - every cache read-modify-write runs under `<cache file>.lock`, with a 5 s timeout;
      a lock failure skips the save with a warning;
    - `get_all_cached_issues` merges instead of overwriting, and disk labels win for
      entries changed since the load;
    - old and new installs don't exclude each other on the traffic log;
  - in the #450 section, delete "Until MW2's lock lands, a poll running at the same time
    can overwrite it."

## ALGORITHM

See WHAT. Key sets:
- fetched: full refresh → all keys; incremental → `reread_keys`;
- link-only: identity changed across `update_cache_links`, minus fetched;
- removed: `issues_snapshot − final keys`.

## DATA

Return value unchanged: `list(cache_data["issues"].values())`, this call's data.

## Tests first

`tests/github_operations/issues/test_cache_locked_merge.py` (from step 6). Simulate "another
process writes during the network phase" from inside a mocked manager call: a
`side_effect` that writes the file, for example with `set_issue_labels_in_cache` or
`_save_cache_file`, then returns the API result. A lock held across that call would make
`set_issue_labels_in_cache` time out, so these tests also guard the no-lock-across-network
rule.

1. Incremental: a label written meanwhile for an issue this call did not fetch survives
   the save.
2. A fetched key whose disk entry changed meanwhile is saved with the disk `labels`; the
   rest of the entry (e.g. `title`) is this call's.
3. Removed: a blocked issue re-read by `reread_blocked_issues` whose `get_issue` raises
   `IssueIdentityMismatchError` is removed on disk, together with its stamp.
4. Full refresh: an issue another process inserted meanwhile survives; a cached issue
   missing from the open list (not a session issue) is removed.
5. Full refresh with `additional_issues=[n]`: the re-check fails with a generic error,
   so the snapshot copy is restored. It is treated as fetched: this call's entry, and
   the disk `labels` if the disk entry changed meanwhile.
6. Link-only: a parent whose sub-issue list is re-listed (triggered by a re-read child)
   while another process changed its labels → the saved parent has the disk labels, this
   call's `sub_issues` / `sub_issues_listed`, and its disk `cached_at` stamp.
7. Metadata:
   - a newer `last_checked` written meanwhile is kept;
   - `updates_covered_through` and `version` come from this call;
   - on a full refresh `last_full_refresh` is the newer of the two.
8. Return value: equals this call's data even when the disk holds extra issues.
9. Lock failure (`_store.cache_lock` patched with `side_effect=FileLockTimeout("held")`):
   - returns this call's fresh data;
   - the file is unchanged;
   - a "save skipped" warning is logged, and no "API fetch failed" warning.
10. No network while locked: patch `_store.cache_lock` with a context manager that sets
    a flag. Every mocked manager method asserts the flag is off:
    `_list_issues_no_error_handling`, `get_issue`, `list_dependencies`,
    `list_sub_issue_refs`, `_get_issue_no_error_handling`. Also patch
    `mcp_workspace.github_operations.issues.cache_dependencies.search_issues_advanced`
    (the newly-blocked search `reread_newly_blocked_issues` sends on every incremental
    refresh, through `issue_manager._github_client`) with a side effect that asserts
    the flag is off, then returns an empty result.
    - Run `get_all_cached_issues` (incremental, with an additional issue and a link
      re-list) and `refresh_issue_in_cache`.
    - Assert the lock was entered at least once.

Retargets:

- `test_cache_rate_limit.py`: `_SAVE_TARGET =
  "mcp_workspace.github_operations.issues._cache_io._save_cache_file"`.
- `test_cache_additional.py`: patches of `issues.cache._save_cache_file` →
  `issues._cache_io._save_cache_file`. Point the patched cache path at `tmp_path` instead
  of `tempfile.gettempdir()`, because the merge reloads the real file. Read the saved data
  from `mock_save.call_args[0][1]` where a test checks it.
- `test_cache_refresh.py` and other cache tests: fix only tests whose expectation relied
  on the whole-file overwrite. The new expectation must follow the merge rules.

## Checks

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`,
`run_vulture_check`, `check_file_size(max_lines=750)`. Also run the performance tests
serially: `run_pytest_check(markers=["performance"], extra_args=["-n", "0"])`.
Then `run_format_code`, and commit with all changed files as `paths`.

Commit message: `feat(issues): merge get_all_cached_issues saves under the cache lock`

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_7.md`. Implement step 7 only.
> Tests first: the new tests in `test_cache_locked_merge.py` (including "no network while locked"
> and the lock-failure case), and the retargets in `test_cache_rate_limit.py` and
> `test_cache_additional.py`. Then replace step 6 of `get_all_cached_issues` with the
> key-set computation and one `merge_into_cache_file` call; keep `cache.py` ≤ 750 lines.
> Update `docs/release-notes.md`. Run pylint, pytest (`-n auto`, then performance tests
> serially), mypy and vulture, check file sizes, format, and make one commit.
