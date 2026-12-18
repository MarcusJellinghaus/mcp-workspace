# review-plan review log 1

## Round 1 — 2026-12-18

**Findings**:

`pr_info/steps/step_3.md:77` — medium — `manager._get_repository()` runs outside `rate_limit_guard()`, but `_get_repository` lets rate-limit `GithubException`s through (`base_manager.py:473-475`). A rate limit during the repository lookup would therefore escape as a raw `GithubException`, while the issue requires `GitHubRateLimitError` for both `force` values. Move the call inside the guard and add a test: `_get_repository` raising a rate-limit exception → `GitHubRateLimitError`, nothing stored.
`pr_info/steps/step_2.md:123` — low — The cache-miss test (a `feedback` entry without `commented_reviews` is fetched again) tests `PullRequestCache._feedback`, yet it sits in `tests/github_operations/test_pr_feedback_commented_reviews.py`. Test structure should mirror source structure, so place it with the `PullRequestCache` tests under `tests/github_operations/caching/` (e.g. a `test_pull_requests_*.py` file).

**Decisions**:

tasks

- In pr_info/steps/step_3.md (~line 77), move the `manager._get_repository()` call inside the `rate_limit_guard()` block so a rate-limit `GithubException` raised during the repository lookup becomes `GitHubRateLimitError` for both `force` values. Add a test step: when `_get_repository` raises a rate-limit exception, the result is `GitHubRateLimitError` and nothing is stored.
- In pr_info/steps/step_2.md (~line 123), move the cache-miss test (a `feedback` entry without `commented_reviews` gets fetched again) out of tests/github_operations/test_pr_feedback_commented_reviews.py. Put it with the `PullRequestCache` tests under tests/github_operations/caching/, in an existing or new `test_pull_requests_*.py` file.

**Changes**:

applied
applied
applied

## Round 2 — 2026-12-18

**Findings**:

`pr_info/steps/step_1.md:64` — low — The plan's "anything not in `_OK_CONCLUSIONS` fails" rule also turns a completed run with a missing (`None`) conclusion into a failure, and pins that with a test row. Today that case reads as in progress. The issue only adds `startup_failure`, `action_required` and `stale` to the failure set, so this is an undecided extra change. Either drop the test row and leave the case alone, or record it as a decision in summary.md and the release note.

**Decisions**:

tasks

- In pr_info/steps/step_1.md (~line 64), keep a completed run with a `None` conclusion reading as in progress, as it does today. Limit the failure rule to non-`None` conclusions outside `_OK_CONCLUSIONS`, and change the test row so it asserts that a `None` conclusion stays in progress instead of failing.

**Changes**:

applied
applied

## Round 3 — 2026-12-18

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
