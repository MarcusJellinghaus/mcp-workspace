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

## Round 2 — 2027-01-01

**Findings**:

Done checking the code; here is the report.

`pr_info/steps/step_1.md:70` — medium — The pseudo-code reads the entry's `token_id` before checking that the entry is a dict, so a non-dict issue-cache `list_etag[url]`, which does not pass through `load_section`, can raise on every poll instead of falling back. Check the type first and add a non-dict entry to the TESTS cases.

`pr_info/steps/step_2.md:23` — low — `_valid_markers` has no stated rule. It should require `by_sha` and `by_branch` to be dicts with string values, because a non-string stored value would raise in the `updated_at >` merge on every 304.

`pr_info/steps/step_4.md:51` — low — The fallback move of `_log_stale_cache_entries` to `_cache_io.py` omits that `issues/__init__.py:31` imports and re-exports it from `.cache`, so that import must move with it.

**Decisions**:

tasks

- In pr_info/steps/step_1.md (around line 70), change the pseudo-code to check that the `list_etag[url]` entry is a dict before reading `token_id`, so a non-dict entry falls back to a normal fetch instead of raising. Add a non-dict entry case to the step's TESTS.
- In pr_info/steps/step_2.md (around line 23), state the rule for `_valid_markers`: `by_sha` and `by_branch` must be dicts with string values, otherwise the markers are treated as invalid, so a bad stored value cannot raise in the `updated_at >` merge on every 304.

**Changes**:

applied
applied
applied

## Round 3 — 2027-01-01

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
