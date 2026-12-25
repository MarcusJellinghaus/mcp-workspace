# Summary — Issue cache: re-read blocked issues only when their blocked state changed (#522)

## Goal

Every incremental refresh in `get_all_cached_issues` today re-reads each open cached
issue with an open blocker (one `GET /issues/{n}` each), plus every cached issue the
`is:blocked` search reports as newly blocked. After this change the search runs first
and is compared with the cache; an issue is re-read only when the two disagree or its
`cached_at` stamp is older than a fixed age limit (15 min). Fewer re-reads also mean
fewer triggered parent sub-issue re-lists (`_parents_to_relist` is driven by the set of
re-read keys), with no change in `cache_links.py`.

## The rule

For each cached issue not already read in this refresh (`skip_keys`):

| Cache | Search | Action |
|---|---|---|
| blocked (open, `blocked_by_open > 0`) | listed | re-read only if `cached_at` expired |
| blocked | not listed, search complete | re-read (blocker closed or link removed) |
| blocked | not listed, search **not** complete | re-read only if `cached_at` expired |
| not blocked | listed | re-read (newly blocked, as today) |
| not blocked | not listed | no read |

"Not complete" = the search failed (including a search rate limit), returned more than
100 results (truncated page), or GitHub answered `incomplete_results: true`. A missing or
unparseable `cached_at` counts as expired. "Expired" means `now - cached_at > 15 min`.

Unchanged guarantees: "not blocked" is stored only from an issue payload; a rate limit
on the search stays swallowed, one on an issue read propagates; a failed re-read keeps
its old `cached_at`; no cache schema bump; the search still runs only on incremental
refreshes.

Accepted trade-off (from the issue): adding or closing one of several blockers doesn't
change the search result, so `blocked_by_open` and the blocker list can be stale up to
the age limit.

## Architectural / design changes

- **New constant** `BLOCKED_REREAD_MAX_AGE_MINUTES: int = 15` in
  `src/mcp_workspace/constants.py`, next to `DUPLICATE_PROTECTION_SECONDS`. No parameter,
  no config key.
- **New return shape** of `search_blocked_numbers`: `BlockedSearch(numbers: list[int],
  complete: bool)`, a `NamedTuple` in `cache_dependencies.py`. A failure returns
  `BlockedSearch([], False)`, so "search failed" is distinguishable from "nothing
  blocked". `complete` is read from data PyGithub already fetched (`totalCount`,
  `incomplete_results`), so no extra request.
- **One re-read function instead of two.** `reread_blocked_issues` gets the signature of
  the old `reread_newly_blocked_issues` (`issue_manager, repo_identifier, cache_data,
  skip_keys, now`) and applies the rule above in one pass over the cached issues: one
  search, one skip set, one key list, one `_reread_keys` call.
  `reread_newly_blocked_issues` is deleted. Iterating the cache (not the search numbers)
  makes each key appear at most once without dedup code.
- **Private helper** `_expired(cache_data, key, now) -> bool` in `cache_dependencies.py`.
  `cache._needs_fetch` stays untouched.
- **`cache.py`:** step 5b2 becomes a single call; `reread_keys` loses the
  `newly_blocked_keys` term. All new logic lives in `cache_dependencies.py`
  (`cache.py` is close to the 750-line limit).

## Files

Modified (no new source modules):

| File | Change |
|---|---|
| `src/mcp_workspace/constants.py` | add `BLOCKED_REREAD_MAX_AGE_MINUTES` |
| `src/mcp_workspace/github_operations/issues/cache_dependencies.py` | `BlockedSearch`, new `search_blocked_numbers` return, `_expired`, merged `reread_blocked_issues`, module docstring, warning texts |
| `src/mcp_workspace/github_operations/issues/cache.py` | step 5b2 single call, module docstring, step comment |
| `docs/release-notes.md` | new top section |
| `tests/test_constants.py` | test for the new constant |
| `tests/github_operations/issues/conftest.py` | default stub returns `BlockedSearch([], True)` |
| `tests/github_operations/issues/test_cache_newly_blocked.py` | search tests on the new shape + incomplete case; stubs; drop `TestRereadNewlyBlockedIssues` |
| `tests/github_operations/issues/test_cache_dependencies.py` | rule matrix test; failure tests on the new signature |
| `tests/github_operations/issues/test_cache_links.py` | stub on the new shape |
| `tests/github_operations/issues/test_cache_links_sub_issues.py` | stub on the new shape; two-refreshes-in-a-row test |
| `tests/github_operations/issues/test_cache_refresh_issue.py` | stub on the new shape |

No files are created other than these plan files.

## Steps

1. [step_1.md](step_1.md) — `search_blocked_numbers` returns `BlockedSearch(numbers, complete)`; behaviour of the re-reads unchanged.
2. [step_2.md](step_2.md) — the new re-read rule: age-limit constant, `_expired`, merged `reread_blocked_issues`, `cache.py` step 5b2, docstrings and warning text.
3. [step_3.md](step_3.md) — release notes.
