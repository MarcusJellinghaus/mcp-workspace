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
