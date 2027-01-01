# Step 1: list a parent's sub-issues only when the cached list can be stale

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_1.md`, then implement
> step 1 only. Write the tests first, then the code and docs. Follow the
> project's rules for tools and checks.

## WHERE

- `src/mcp_workspace/github_operations/issues/cache_links.py`
- `src/mcp_workspace/github_operations/issues/cache.py`
- `tests/github_operations/issues/test_cache_links_sub_issues_trigger.py` (new)
- `tests/github_operations/issues/test_cache_links_sub_issues.py`
- `tests/github_operations/issues/test_cache_links_sub_issues_relist.py`
- `docs/release-notes.md`

## WHAT

```python
def _cached_parent_key(
    parent: IssueParentData | None, issues: Mapping[str, IssueData], repo_full_name: str
) -> str | None: ...

def _is_listed(parent: IssueData, repo_full_name: str, child: IssueData) -> bool: ...

def _parents_to_relist(
    cache_data: CacheData,
    repo_full_name: str,
    reread_keys: set[str],
    previous: Mapping[str, IssueData],
    *,
    force: bool,
) -> set[str]: ...

def update_cache_links(
    manager, repo_identifier, cache_data, reread_keys,
    previous: Mapping[str, IssueData], *, force: bool,
) -> int: ...
```

## HOW

- `_refresh_parent_keys` uses `_cached_parent_key`; it still drops `key` itself
  and duplicates.
- `get_all_cached_issues` passes `loaded` to `update_cache_links`. Do not use
  `issues_snapshot`: it is taken after the additional issues were fetched.
- `prev_parents` stays in `cache.py` for `_save_fetched_keeping_parents`.
- Never change a cache entry in place.

## ALGORITHM

```
for key in reread_keys & issues.keys():
    child, old = issues[key], previous.get(key)
    parent = _cached_parent_key(child.parent)
    old_parent = _cached_parent_key(old.parent) if old is not None else parent
    moved = old_parent != parent
    if moved and old_parent: mark old_parent
    if parent and (force or moved or (old is not None and old.updated_at != child.updated_at)
                   or not _is_listed(issues[parent], repo, child)): mark parent
```

`_is_listed`: true when any entry of `parent.get("sub_issues") or []` has the
same `repo_full_name` (case-insensitive), `number` and `state` as the child in
this repo.

## DATA

- `_parents_to_relist` returns the set of parent cache keys (`str`).
- `previous` is `dict[str, IssueData]` keyed by issue number as string.
- No change to the cache file format.

## TESTS

Use the builders in `_sub_issue_cache_helpers.py`. Every test parent has a list
containing the child unless the case is about a missing entry.

**New file `test_cache_links_sub_issues_trigger.py`**

1. One parametrized test calling `update_cache_links` with a `Mock` manager,
   `reread_keys={"2"}`, asserting `_listed_parents(manager)`:

| Case | Expected |
|---|---|
| unchanged child | `[]` |
| only `updated_at` differs | `[1]` |
| list entry state differs from child state | `[1]` |
| child not in `previous`, not in list | `[1]` |
| child not in `previous`, listed with same state | `[]` |
| parent's `sub_issues` is `None` | `[1]` |
| list has same number from another repo only | `[1]` |
| list entry repo differs only in case | `[]` |
| child's `parent` repo differs only in case from the old one | `[]` |
| moved 1 → 3, same `updated_at`, parent 3 already lists the child | `[1, 3]` |
| unlinked (`parent` now `None`) | `[1]` |
| `force`, unchanged, parent counts `{0, 0}` stored and listed | `[1]` |

2. Poll tests with `_run` (second poll: seed `None`, `now=_LATER`):
   - Label-only change (new `updated_at`) returned by both polls → one listing
     in total.
   - Unchanged child returned by both polls → no listing.
   - `update_cached_issue` writes the child as closed (patch
     `cache_links._get_cache_file_path` to the cache file; `loaded` is the
     seeded issues), then a poll returns the same child → parent listed.
   - Lagging answer: child is closed, `list_sub_issue_refs` still returns it
     open → the next poll that reads the child lists again.
   - `force_refresh=True`, equal counts, open child in the refresh, listing
     raises `GithubException(500, ...)` → the next poll lists the parent.

**Existing tests**

- `test_two_refreshes_in_a_row`: the first run now asserts
  `list_sub_issue_refs.assert_not_called()`. Reword the `TestRereadKeysTrigger`
  class docstring: children read in any way can trigger their parent.
- `test_cache_links_sub_issues_relist.py`: pass entries as `previous` in the
  direct `update_cache_links` calls (`test_no_mutation` passes the snapshot).
- No other existing test should need a changed expectation.

**Slow or integration tests:** none.

## Docs

Say what the code does and why, not what changed.

- `cache_links.py`: module docstring and the docstrings of `_parents_to_relist`
  and `update_cache_links`. Include why both `updated_at` and the cached list are
  compared: activity on one child refreshes the whole list, and
  `update_cached_issue` / `_save_fetched_keeping_parents` store a child's new
  state without listing the parent.
- `cache.py`, step 5b3 comment: replace "Every issue read in this call triggers a
  sub-issue re-list of its parent" with a short statement that a read issue
  triggers it only when the cached list can be stale.
- `docs/release-notes.md`: new section at the top,
  `## Next minor release — fewer sub-issue listings (#544)`, naming the saving
  and the accepted delay described in the summary.
