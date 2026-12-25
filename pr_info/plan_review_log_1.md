# review-plan review log 1

## Round 1 — 2026-12-25

**Findings**:

pr_info/steps/step_1.md:38 — medium — Step 1 adds `closedByPullRequestsReferences(includeClosedPrs: true)` to `_TIMELINE_PRS_QUERY`, which is sent through `graphql_query`. That call raises on any `errors` key, so one closing PR the token can't read (for example in a private repository) would make the whole branch lookup fail where it works today. #440 names this case as one that must not fail the lookup. The step should either send the request through `requestJsonAndCheck` and treat an unreadable closing list as "no closing PRs", or take "closes the issue" from data on the PR itself, and add a test for the partial-error answer.
pr_info/steps/step_3.md:80 — medium — The "windows touch" test (matches on lines 2 and 4, `context_lines=1`) actually overlaps on line 3, so it repeats the overlap test on line 81. No test covers windows that touch without sharing a line (for example lines 2 and 5), which is the `start <= last_end` edge case the issue requires joining.
pr_info/steps/step_2.md:74 — low — No test shows that a timeline PR by an untrusted same-repo author gets the `[untrusted @login]` prefix. Without one, nothing pins the issue's rule that author trust stays unchanged for the newly shown PRs.

**Decisions**:

tasks

- In pr_info/steps/step_1.md (around line 38): one closing PR the token can't read must not make the whole branch lookup fail, as #440 requires. Pick one of two fixes. (a) Send `_TIMELINE_PRS_QUERY` with `closedByPullRequestsReferences(includeClosedPrs: true)` through `requestJsonAndCheck` instead of `graphql_query`, and treat an unreadable or errored closing list as 'no closing PRs'. (b) Decide 'closes the issue' from data on the PR itself. Either way, add a test where the GraphQL answer has both `data` and an `errors` entry for an unreadable closing PR, and check that the lookup still succeeds.
- In pr_info/steps/step_3.md (around line 80): fix the 'windows touch' test so it doesn't repeat the overlap test on line 81. Use matches whose windows touch without sharing a line, for example lines 2 and 5 with `context_lines=1` (windows 1-3 and 4-6). Assert they are joined into one block, which covers the `start <= last_end` edge case.
- In pr_info/steps/step_2.md (around line 74): add a test where a timeline PR whose author is an untrusted same-repo user is shown with the `[untrusted @login]` prefix. This pins the rule that author trust stays the same for the newly shown PRs.

**Changes**:

applied
applied
applied
applied
