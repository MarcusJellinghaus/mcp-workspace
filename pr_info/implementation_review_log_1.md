# review-implementation review log 1

## Round 1 — 2026-12-25

**Findings**:

`src/mcp_workspace/github_operations/issues/cache_dependencies.py:118` — low — `_expired` repeats the stamp logic of `cache._needs_fetch` (`cache.py:111-118`): missing stamp → stale, parse, `ValueError` → stale, compare with a minutes limit. Only the limit differs. One shared helper that takes the limit in minutes would remove the copy without adding lines to `cache.py`. The plan chose to leave `_needs_fetch` alone, so this is optional.
`tests/github_operations/issues/test_cache_links_sub_issues.py:384` — low — `test_two_refreshes_in_a_row` run 2 checks only that `get_issue` and `list_sub_issue_refs` were not called. It never checks that run 2 was an incremental refresh that ran the `is:blocked` search. If run 2 were skipped by duplicate protection or turned into a full refresh, the test could pass without testing the age-limit rule. Replace the lambda stub with a `Mock` and assert it was called in run 2.

**Decisions**:

tasks

- In tests/github_operations/issues/test_cache_links_sub_issues.py, test_two_refreshes_in_a_row (around line 384): replace the lambda stub for the `is:blocked` search (search_blocked_numbers) with a Mock, and assert that run 2 called it. This proves run 2 was an incremental refresh that ran the blocked search, not one skipped by duplicate protection or turned into a full refresh. Keep the existing assertions that get_issue and list_sub_issue_refs were not called in run 2.

**Changes**:

applied
applied

## Round 2 — 2026-12-25

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
