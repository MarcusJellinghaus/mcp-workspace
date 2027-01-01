# review-plan review log 1

## Round 1 — 2027-01-01

**Findings**:

pr_info/steps/step_4.md:58 — high — Step 4 breaks an existing test, contradicting `summary.md:61`. `test_missing_or_failed_fetch_keeps_cached_copy` (`tests/github_operations/issues/test_cache_additional_fetch.py:226`) runs an incremental refresh on a real `IssueManager` with the string token `"test-token"` and patches only `_list_issues_no_error_handling`. The new path therefore unpacks a `Mock` from `requestJsonAndCheck`, raises `TypeError`, returns the stale cache with a WARNING, and the 404 case fails (by reading the code, not run). The step should name this test and say how it stays green, either by having `conditional_get` treat a non-`(headers, data)` answer as an unexpected shape (return `None`) or by listing the test as changed; correct the "mock managers have no string token" rule to match.

**Decisions**:

tasks

- In pr_info/steps/step_4.md (around line 58), specify that `conditional_get` treats a `requestJsonAndCheck` answer that is not a `(headers, data)` pair as an unexpected shape and returns `None` rather than raising on unpacking. Name `test_missing_or_failed_fetch_keeps_cached_copy` (tests/github_operations/issues/test_cache_additional_fetch.py:226), which uses a real `IssueManager` with a string token and patches only `_list_issues_no_error_handling`, and state that it must stay green unchanged, including the 404 case, consistent with summary.md:61. Verify that the step's handling of a `None` return actually leads to that outcome, and say so in the step. Correct the "mock managers have no string token" rule to match, and update any other step or summary.md text that describes `conditional_get`'s return behaviour.

**Changes**:

applied
applied
