# review-implementation review log 1

## Round 1 — 2026-12-05

**Findings**:

`src/mcp_workspace/github_operations/issues/cache_links.py:155` — low — With `force=True`, rule 4 (payload counts equal stored counts → keep) is skipped, so rule 5 clears any sub-issue list whose payload `sub_issues_total` still reads 0. This undoes what rule 4 is meant to protect: a first sub-issue found by a child-triggered re-list while the parent's payload lags. It happens when `refresh_issue_in_cache` is called on that parent (`cache_links.py:440`, always `force=True`), and on a full refresh during the lag window. The list then stays empty until the next child trigger or full refresh. Fix: when `force` is set and the total is 0 but the entry has stored counts equal to the payload, keep the list instead of clearing it.

**Decisions**:

tasks

- In src/mcp_workspace/github_operations/issues/cache_links.py around line 155, change the force=True path so a sub-issue list is not cleared only because the payload's sub_issues_total is 0. If the entry's stored counts equal the payload counts, keep the cached list. This protects a sub-issue that a child-triggered re-list found while the parent's payload still lags. Clear the list as before in every other case.
- Add a unit test for this case. Set up a cached parent whose sub-issue list came from a child-triggered re-list, with stored counts equal to a payload where sub_issues_total is 0. Call refresh_issue_in_cache on that parent, and also run a forced full refresh. Assert that both keep the sub-issue list. Add a matching test where the stored counts differ from the payload (for example, stored total 1 and payload total 0) and assert that the list is cleared.

**Changes**:

applied
applied
applied

## Round 2 — 2026-12-05

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
