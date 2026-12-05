# review-plan review log 1

## Round 1 — 2026-12-05

**Findings**:

pr_info/steps/step_6.md:68 — high — With the gate in this order, a sub-issue found by a child-triggered re-list is deleted again on the next poll. Rule 4 (payload `total == 0` → `clear`) runs before the comparison with the stored counts. A triggered re-list of a parent whose payload still says 0 stores `sub_issues_listed = {total: 0, completed: 0}` together with the refs it found. On the next poll the parent is not triggered and its cached payload is still 0, so rule 4 clears the list without a call. It stays gone until the next full refresh, which breaks the acceptance criterion "a parent whose payload count is still 0 is listed and its first sub-issue found". Fix: when not forced and the payload counts equal the stored counts, return `keep` before the zero-count clear. Add a test that runs a second incremental poll after the gate-override poll.
pr_info/steps/summary.md:64 — high — The same gate-order defect sits in the summary's rule list (rules 4 and 5). It must be fixed together with step 6, because steps 7 and 8 reuse `link_action` and inherit the bug: a parent re-listed by `refresh_issue_in_cache` with payload 0 loses its list at the next poll.
pr_info/steps/step_7.md:63 — medium — The gate-override test covers only the poll that does the listing. Nothing checks that the found refs survive a following incremental poll in which neither the parent nor the child is re-read. That test would have caught the step 6 defect.
pr_info/steps/step_8.md:46 — medium — `refresh_issue_in_cache` re-lists only the child's new parent. It also writes the new `parent` to the file, so the next poll loads it into `prev_parents` and can no longer see that the parent changed. The old parent then keeps a stale child ref until the next full refresh. The issue requires "a changed `parent` re-lists both the old and the new parent". Fix: compare `cached.get(key, {}).get("parent")` with the new `parent` and also re-list the old parent when it is open, cached and in the same repo. Add a test for it.
pr_info/steps/summary.md:120 — medium — The issue requires a release note saying that the hub machine and the Jenkins agents must update mcp-workspace together (schema v3). The plan keeps that text only in `pr_info`, which is deleted later. No step adds an entry to `docs/release-notes.md`, where every feature records its note. Add it to a step, for example step 6 (the schema bump) or step 8.

**Decisions**:

tasks

- Fix the gate order in pr_info/steps/step_6.md (around line 68): when not forced and the payload counts equal the stored `sub_issues_listed` counts, return `keep` before the payload `total == 0` → `clear` rule. A list found by a triggered re-list must survive later untriggered polls. Add a planned test that runs a second incremental poll after the gate-override poll and asserts that the found sub-issue refs are still there.
- Apply the same gate-order fix to rules 4 and 5 in pr_info/steps/summary.md (around line 64) so that it matches step 6. Steps 7 and 8 reuse `link_action`, so they pick up the corrected order.
- In pr_info/steps/step_7.md (around line 63), extend the gate-override test plan: after the listing poll, run another incremental poll in which neither the parent nor the child is re-read, and assert that the found refs are kept.
- In pr_info/steps/step_8.md (around line 46), make `refresh_issue_in_cache` compare the cached `parent` (`cached.get(key, {}).get("parent")`) with the new `parent`. When they differ, also re-list the old parent if it is open, cached and in the same repo. Add a planned test for a changed parent that checks both the old and the new parent are re-listed.
- Add a planned `docs/release-notes.md` entry to a step (step 6, the schema bump, or step 8) saying that the hub machine and the Jenkins agents must update mcp-workspace together (cache schema v3). Update the summary's file list to match.

**Changes**:

applied

## Round 2 — 2026-12-05

**Findings**:

pr_info/steps/step_7.md:33 — medium — Two save paths in `get_all_cached_issues` skip the link step: the duplicate-protection return and the stale-cache fallback. Both still write the issues re-fetched in step 2 through `merge_into_cache_file`, including their new `parent`. On the next poll, `prev_parents` already holds that new parent, so the change is missed. If a child was re-parented or unlinked, its old parent keeps a stale child ref until the next full refresh. This is the gap round 1 fixed for `refresh_issue_in_cache` (step 8), and it breaks the requirement that "a changed `parent` re-lists both the old and the new parent". Fix: either run the parent re-list for `fetched_keys` before `merge_into_cache_file` on these two paths, or keep the cached `parent` when the link step doesn't run. Add a test for the duplicate-protection path.

**Decisions**:

tasks

- In pr_info/steps/step_7.md (around line 33), fix the two `get_all_cached_issues` save paths that skip the link step: the duplicate-protection return and the stale-cache fallback. On both paths, keep each issue's cached `parent` value when writing through `merge_into_cache_file` instead of the newly fetched one. The next poll then still finds the parent change in `prev_parents` and re-lists both the old and the new parent. Add a planned test: a child is re-parented, the next poll takes the duplicate-protection path, and the following poll re-lists the old parent and drops its stale child ref.

**Changes**:

applied
applied

## Round 3 — 2026-12-05

**Findings**:

pr_info/steps/step_7.md:35 — high — A child-triggered parent re-list that fails is never retried, but the issue requires "a failed listing is retried at the next poll" and "closing a child updates the parent's progress". Two cases lose it: `apply_link` hits a non-rate-limit error and keeps the entry, or `update_cache_links` stops on a rate limit before it reaches the parent. The trigger lives only in this poll's `reread_keys`. The parent's cached payload counts still equal its `sub_issues_listed`, because the parent is not re-read when its `updated_at` doesn't move. So the next poll's gate rule 4 returns `keep`, and progress stays stale until the next full refresh (24 h). The step 6 retry test covers only the count-gated `blocked_by` case. Fix: persist a pending re-list on the parent when its triggered listing fails or is skipped, so the next poll's `link_action` lists it, and add a test with two polls (first listing fails, second lists it). Or, if that is out of scope, record this as a known limitation in summary.md "Decisions taken in planning" and narrow the retry claim to count-gated listings.

**Decisions**:

tasks

- In pr_info/steps/step_7.md (around line 35), make a failed or skipped child-triggered parent re-list retry at the next poll. When `apply_link` hits a non-rate-limit error on a triggered parent, or `update_cache_links` stops on a rate limit before it reaches a triggered parent, persist a pending re-list marker on that parent's cache entry. The next poll's `link_action` must treat a parent with this marker as forced and list it, even when the payload counts equal `sub_issues_listed`. Clear the marker after a successful listing. Update the rule list in pr_info/steps/summary.md to match. Add a planned two-poll test: the first poll's triggered listing fails and sets the marker, the second poll lists the parent and clears the marker.

**Changes**:

applied
applied

## Round 4 — 2026-12-05

**Findings**:

Review finished: one high finding. The other gaps I found are low, so I left them out under the round-4 rule.

pr_info/steps/step_8.md:54 — high — `refresh_issue_in_cache` never sets `sub_issues_relist_pending` when a parent re-list fails (non-rate-limit error: `apply_link` returns `cached[pkey]` unchanged) or is skipped by a rate limit (`except GitHubRateLimitError` before the parent loop). For the old parent of a re-parented or unlinked child, nothing retries it: this call has already written the child's new `parent` to the file. The next poll's `prev_parents` therefore matches the new parent and the old parent is not triggered. The old parent's cached payload counts still equal `sub_issues_listed`, so it keeps a stale child ref until the next full refresh. This breaks "a changed `parent` re-lists both the old and the new parent" and "a failed listing is retried at the next poll". Fix: write `{**cached[pkey], "sub_issues_relist_pending": True}` into `updates` for every parent key whose listing failed or was not reached, then add a test (re-parented child, old parent's listing raises `GithubException(500)` → saved old parent has the marker → the next poll lists it).

pr_info/steps/step_7.md:44 — high — This line claims "`refresh_issue_in_cache` (step 8) needs no change". That is only true when the listing succeeds; a failed or skipped parent re-list there must set the pending marker too (the step_8.md:54 finding). Correct the statement so steps 7 and 8 agree.

**Decisions**:

tasks

- In pr_info/steps/step_8.md (around line 54), make `refresh_issue_in_cache` set the retry marker on parents it fails to list. For every parent key whose triggered listing fails (a non-rate-limit error, where `apply_link` returns `cached[pkey]` unchanged) or is never reached (a `GitHubRateLimitError` before or during the parent loop), write `{**cached[pkey], "sub_issues_relist_pending": True}` into `updates`. Add a planned test: a child is re-parented, the old parent's listing raises `GithubException(500)`, the saved old parent carries the marker, and the next poll lists it and clears the marker.
- In pr_info/steps/step_7.md (around line 44), correct the claim that `refresh_issue_in_cache` (step 8) needs no change. State that step 8 must also set `sub_issues_relist_pending` when a parent re-list fails or is skipped, so that steps 7 and 8 agree.

**Changes**:

applied
applied
applied

## Round 5 — 2026-12-05

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
