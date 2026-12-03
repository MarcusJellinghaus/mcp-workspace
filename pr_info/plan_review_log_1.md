# review-plan review log 1

## Round 1 — 2026-12-03

**Findings**:

`pr_info/steps/step_5.md:116` — medium — The test "#7 cached as blocked → read once" passes even without the shared skip set: the newly-blocked filter drops entries with `blocked_by_open > 0` on its own. To test the skip set, the mocked `reread_blocked_issues` re-read of #7 must return `blocked_by_open` 0 (now unblocked) while the search still returns 7. Only `skip |= reread_blocked_issues(...)` then stops a second `get_issue(7)`. Specify that setup.
`pr_info/steps/step_3.md:159` — medium — The hostname test only covers the URL-host-vs-own-host check. The acceptance criterion "a hostname mismatch between the blocker and the allowed repos" (issue point 4, "Compare the hostname too") is the check where the allowed-repos map key includes the host. For example, `blocker="owner/ghe#5"` on a github.com workspace, with reference project `ghe` on ghe.corp.com, must give the "not allowed" error with no write. Add that case. Without it, a map keyed on `owner/repo` alone would still pass.
`pr_info/steps/step_6.md:57` — low — `test_cache_blocked_query_accepted` builds the query itself instead of reusing the one in `search_blocked_numbers` (`step_5.md:63`), so the two can drift apart. The acceptance asks for "the cache step's exact advanced-search query". Put the query in one small helper in `cache_dependencies.py`, used by both, e.g. `blocked_search_query(repo_identifier)`.

**Decisions**:

tasks

- In pr_info/steps/step_5.md (around line 116), rewrite the setup for the test '#7 cached as blocked → read once' so it actually exercises the shared skip set. The mocked reread_blocked_issues re-read of #7 must return blocked_by_open == 0 (now unblocked), and the search must still return 7. Assert that get_issue(7) is called exactly once, so only `skip |= reread_blocked_issues(...)` prevents the second read.
- In pr_info/steps/step_3.md (around line 159), add a hostname test case where the allowed-repos map key includes the host. Example: blocker='owner/ghe#5' on a github.com workspace, with reference project 'ghe' on ghe.corp.com. It must return the 'not allowed' error and perform no write. This proves a map keyed on owner/repo alone would fail.
- In pr_info/steps/step_5.md (around line 63) and pr_info/steps/step_6.md (around line 57), specify a single helper `blocked_search_query(repo_identifier)` in cache_dependencies.py that builds the advanced-search query. search_blocked_numbers and test_cache_blocked_query_accepted must both use it, so the test checks the exact query the cache step sends instead of rebuilding it.

**Changes**:

applied
applied
applied
applied

## Round 2 — 2026-12-03

**Findings**:

`pr_info/steps/step_3.md:163` — medium — The self-link check (`step_3.md:91`) compares manager identity (`blocker_mgr is manager`), but the tests patch `IssueManager` with one shared `return_value`, so every construction returns the same mock. As a result, the self-link tests pass even if the check is wrong, and the cross-repo tests can't tell the two managers apart. Fix: give the patched class a `side_effect` that returns a distinct mock per construction, and add the negative case `number=5, blocker="owner/sibling#5"` → write proceeds, no "cannot block itself". This proves the check compares repo and number (issue point 5), not the number alone.

**Decisions**:

tasks

- In pr_info/steps/step_3.md (around line 163), change the IssueManager patch setup so each construction returns its own mock: use a `side_effect` that returns a new mock per call, not one shared `return_value`. The self-link and cross-repo tests then exercise the `blocker_mgr is manager` check at step_3.md:91. Also add the negative case number=5, blocker='owner/sibling#5'. It must go ahead with the write and must not return the 'cannot block itself' error, which proves the check compares repo and number, not the number alone.

**Changes**:

applied
applied

## Round 3 — 2026-12-03

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
