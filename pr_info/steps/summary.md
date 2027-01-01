# Summary: re-list a parent's sub-issues only when the cached list can be stale (#544)

## Problem

The poll's link step lists a parent's sub-issues whenever one of its children
was read. The `since` overlap returns the last changed issue on every poll, so
its parent is listed every time although nothing changed.

## New trigger rule

For each child read in the poll, with `old` = its cache entry before the poll:

| Parent to list | Condition |
|---|---|
| old parent | `old` exists and `parent` changed |
| current parent | `force`, or `parent` changed, or `updated_at` changed, or the parent's cached `sub_issues` has no entry for the child with the same state |

- "`parent` changed" and "`updated_at` changed" are false when `old` does not exist.
- A missing or `None` `sub_issues` list counts as "no entry".
- Repository names are compared case-insensitively.

## Design changes

- **The trigger compares, it no longer only observes reads.** It uses the
  child's old entry and the parent's cached list.
- **A parent is reduced to one value:** `_cached_parent_key` returns the cache
  key of a same-repo, cached parent, else `None`. "Moved" is a key comparison.
  `_refresh_parent_keys` uses the same helper.
- **Signature:** `update_cache_links` and `_parents_to_relist` take `previous`
  (the entries before the poll, `loaded` in `get_all_cached_issues`) instead of
  `prev_parents`. `_parents_to_relist` also takes `force`.
- `prev_parents` stays in `cache.py` for the saves that skip the link step.

Unchanged: `link_action`, the `sub_issues_relist_pending` marker, the daily full
refresh, `refresh_issue_in_cache` behaviour, the cache file format and version.

## Accepted behaviour change

Sibling order, and changes no read child reveals (child in another repo, deleted
child, link change that doesn't move `updated_at`), can show up later, at the
latest with the full refresh.

## Files

No new folders or modules.

| File | Change |
|---|---|
| `src/mcp_workspace/github_operations/issues/cache_links.py` | modify: trigger rule, docstrings |
| `src/mcp_workspace/github_operations/issues/cache.py` | modify: pass `loaded`, comment (file is near the 750-line limit: no net growth beyond the comment) |
| `tests/github_operations/issues/test_cache_links_sub_issues_trigger.py` | **create** |
| `tests/github_operations/issues/test_cache_links_sub_issues.py` | modify: `test_two_refreshes_in_a_row` |
| `tests/github_operations/issues/test_cache_links_sub_issues_relist.py` | modify: `update_cache_links` argument |
| `docs/release-notes.md` | modify: new entry |

## Steps

- [Step 1](./step_1.md): new trigger rule with tests and docs (one commit).
