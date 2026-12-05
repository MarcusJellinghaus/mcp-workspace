# Issue #450 — Issue cache: dependency refs, sub-issue hierarchy and single-issue refresh

Part of epic MarcusJellinghaus/mcp_coder#1561 (step MW1: W-1 links in the cache, W-3 refresh one issue).

## Goal

- `get_all_cached_issues()` returns, per cached issue, the blocked-by refs and the epic hierarchy
  (`sub_issues` refs on the parent, `parent` on the child), kept current by the poll at minimal API cost.
- New `refresh_issue_in_cache(repo_identifier, issue_manager, number)` updates one cached entry.
- Cache schema v2 → v3 (one full refresh fills the new fields).

## Architectural / design changes

### Data model (`issues/types.py`)

New `NotRequired` fields on `IssueData` (readers use `.get()`):

| Field | Type | Source |
|---|---|---|
| `sub_issues_total`, `sub_issues_completed` | `int \| None` | raw `sub_issues_summary` (lagging; re-list trigger only, never progress) |
| `parent` | `IssueParentData \| None` = `{repo, number}` | raw `parent_issue_url`, dedicated URL parser |
| `blocked_by` | `list[IssueRefData] \| None` | `IssueManager.list_dependencies(..., "blocked_by")` |
| `sub_issues` | `list[IssueRefData] \| None` | new `IssueManager.list_sub_issue_refs` |
| `blocked_by_listed` | `dict[str, int \| None]` `{open, total}` | payload counts at listing time |
| `sub_issues_listed` | `dict[str, int \| None]` `{total, completed}` | payload counts at listing time |
| `sub_issues_relist_pending` | `bool` (step 7) | set when a child-triggered re-list failed or was skipped; cleared by the next successful listing |

- `IssueRefData` TypedDict `{repo_full_name, number, state}`; `DependencyRef` (NamedTuple) is converted at the cache boundary.
- No `blocking` list (D-17): the hub inverts `blocked_by` across repos.
- Epic progress = count of `state` values in the parent's `sub_issues` refs. No extra field.
- An absent field and `None` mean the same: "not fetched". A count of 0 removes the list and its stored counts (keys dropped, no call), so the cache file does not grow a `null` pair on every issue.

### IssueManager

New mixin `issues/issue_reads_mixin.py` (`IssueReadsMixin`; `manager.py` is near the 750-line cap):
- `list_sub_issue_refs(repo_full_name, number) -> list[DependencyRef]` — `/repos/{repo}/issues/{n}/sub_issues`, `per_page` 100, never GETs the parent.
- `_get_issue_no_error_handling(number) -> IssueData` — raising single-issue read (404 / 410 / 5xx / network propagate; `None` repo → `RuntimeError`; PR → `ValueError` via raw payload; fills `base_branch` / `base_branch_error`).
- Shared private helper `_issue_refs(manager, url, per_page)` builds the `PaginatedList` → `DependencyRef`s; `list_dependencies` uses it too.

### Cache

New module `issues/cache_links.py`. It imports only `types`, `_cache_io`, `base_manager`, `caching.errors` and `utils` (never `cache` or `cache_dependencies`), so there is no import cycle. `cache.py` and `cache_dependencies.py` import it.
- `carry_over_links(new, previous)` — the one carry-over helper. Every entry writer uses it, so re-read issues keep their lists.
- `link_action(entry, kind, *, force, triggered)` — the gate, a pure function returning `"list" | "clear" | "keep"`.
- `apply_link(manager, repo_full_name, entry, kind, action)` — does the listing, returns a new entry dict. Raises `GitHubRateLimitError` (raw ones are converted); any other failure logs a warning and returns the entry unchanged.
- `update_cache_links(manager, repo_identifier, cache_data, reread_keys, prev_parents, *, force) -> int` — the poll's link step; returns the number of link calls.
- `refresh_issue_in_cache(...)` — single-issue refresh, reusing `link_action` / `apply_link`.

`_cache_io.py`:
- `merge_into_cache_file(path, issues, cached_at)` replaces `cache._save_fetched_issues` (reload → merge entries / stamps / drops → save; never touches metadata). It is the single write point MW2 will lock.
- `_log_cache_metrics` gains a `"links"` action.

`cache.py` (`get_all_cached_issues`):
- `prev_parents` map taken right after loading (before step 2 overwrites fetched entries).
- Step 5 writes fresh issues through `carry_over_links` (previous = `issues_snapshot`, correct on full and incremental refresh).
- The link step runs after 5b2, outside the `if not was_full_refresh` branch, with `force=was_full_refresh` and the re-read keys (`fresh_dict`, `fetched_keys`, put-back keys, `reread_blocked_issues` keys, `reread_newly_blocked_issues` keys).
- `CACHE_SCHEMA_VERSION = 3`.

### Gate rules (`link_action`)

Run in this order; the first that matches wins:
1. entry not open → `keep` (closed issues and closed parents never list)
2. `triggered` (sub-issues only: child trigger) or the entry's `sub_issues_relist_pending` marker → `list` (overrides both count gates)
3. payload `total` is `None` (no summary) → `keep` (unknown ≠ zero)
4. not `force` and current payload counts == stored counts (`f"{kind}_listed"`) → `keep`. This runs before the zero clear, so a list found by a triggered re-list while the payload still says 0 (stored `{0, 0}`) survives later untriggered polls.
5. `total == 0` → `clear` if the entry holds the list or stored counts, else `keep`
6. otherwise (`force`, or counts ≠ stored) → `list`

### Child trigger and re-parenting

For each re-read key: the entry's `parent` and its `prev_parents` value (when different) mark their parent for a sub-issue re-list if the parent is in the same repo and cached. Rule 1 skips closed parents. A re-list never changes `cached_at`.

A triggered re-list that fails (non-rate-limit error) or is not reached because a rate limit stopped the link step sets `sub_issues_relist_pending: True` on the parent (a new dict; old list and stored counts kept). The trigger exists only in this poll's re-read keys, so without the marker the retry would wait for the full refresh. Rule 2 lists a marked parent at the next poll; a successful listing (or a clear) drops the marker. The marker is a link field, so `carry_over_links` keeps it.

The duplicate-protection return and the stale-cache fallback skip the link step. They write the step-2 entries with the cached `parent` kept (`cache_links.keep_cached_parents`), so the next poll still sees the change against `prev_parents`.

`refresh_issue_in_cache` does the same for its one issue: it compares the cached `parent` with the new one and, when they differ, re-lists the old parent too. Otherwise its write of the new `parent` would hide the change from the next poll's `prev_parents`.

## Decisions taken in planning

- The issue's mechanisms are followed as written. The alternatives discussed in review were not adopted: a "cache disagrees with child" trigger, dropping the re-read keys, a single carry-over pass.
- Known cost, per the issue's design: a blocked child is re-read on every incremental poll (`reread_blocked_issues`), so it re-lists its parent on every poll (one call per such parent). "Unchanged issue costs no link calls" is tested with non-child issues.
- `blocked_by_total` / `sub_issues_total` `None` → no call, keep the existing list.
- `refresh_issue_in_cache` lists whenever the count is non-zero (`force=True`), ignoring the stored counts.
- Simplicity: one gate function and one listing function shared by the poll and the single-issue refresh. The save helper lives in `_cache_io.py` and `refresh_issue_in_cache` in `cache_links.py`, so there is no third new module.
- The save helper takes the cache file path as a parameter: tests patch `cache._get_cache_file_path`.
- The mixin imports `_parse_base_branch_fields` from `manager` inside the method (import cycle; tests patch `manager._parse_base_branch_fields`).

## Files

Created:
- `src/mcp_workspace/github_operations/issues/issue_reads_mixin.py`
- `src/mcp_workspace/github_operations/issues/cache_links.py`
- `tests/github_operations/issues/test_manager_issue_reads.py`
- `tests/github_operations/issues/test_cache_carry_over.py`
- `tests/github_operations/issues/test_cache_links.py`
- `tests/github_operations/issues/test_cache_links_sub_issues.py`
- `tests/github_operations/issues/test_cache_links_sub_issues_relist.py`
- `tests/github_operations/issues/_sub_issue_cache_helpers.py`
- `tests/github_operations/issues/test_cache_refresh_issue.py`
- `tests/github_operations/test_github_issue_links_integration.py`

Modified:
- `src/mcp_workspace/github_operations/issues/types.py`
- `src/mcp_workspace/github_operations/issues/manager.py`
- `src/mcp_workspace/github_operations/issues/_cache_io.py`
- `src/mcp_workspace/github_operations/issues/cache.py`
- `src/mcp_workspace/github_operations/issues/cache_dependencies.py`
- `src/mcp_workspace/github_operations/issues/__init__.py`
- `docs/release-notes.md` (steps 6 and 8)
- `tests/github_operations/issues/test_types.py`
- `tests/github_operations/issues/test_dependency_summary.py`
- `tests/github_operations/issues/test_cache_io.py`
- `tests/github_operations/issues/test_cache_full_refresh.py`
- `tests/github_operations/issues/test_cache_refresh.py`
- an existing test module covering the `issues` package exports (or a new `tests/github_operations/issues/test_issues_exports.py`)

## Steps (one commit each)

1. Types: `IssueRefData`, `IssueParentData`, new fields, payload helpers, `issue_to_data`.
2. `IssueReadsMixin` with `list_sub_issue_refs` and the shared `_issue_refs`.
3. Raising single-issue read `_get_issue_no_error_handling`.
4. `merge_into_cache_file` replaces `_save_fetched_issues`.
5. `cache_links.carry_over_links` wired into every existing writer.
6. Link step for blocked-by lists, force flag, rate-limit handling, metrics, schema v3.
7. Sub-issue lists, child trigger, re-parenting, re-read keys.
8. `refresh_issue_in_cache` and the `issues` package exports.
9. Live `github_integration` test.

## Release note

Written to `docs/release-notes.md` in step 6 (step 8 adds the `refresh_issue_in_cache` bullet). The schema goes to v3. Update the hub machine (mcp-coder tool env) and the Jenkins agents together. An install still on v2 forces a full refresh, with link calls, on every poll.
