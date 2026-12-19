# review-plan review log 1

## Round 1 — 2026-12-19

**Findings**:

pr_info/steps/step_3.md:42 — high — The plan imports `RequestException` from `requests.exceptions` into `toolset/_github_common.py`. That breaks the `requests_isolation` import-linter contract (`.importlinter:82`), which allows `requests` only under `mcp_workspace.github_operations.**`, and function-local imports count too. Re-export `RequestException` from `mcp_workspace.github_operations` the way `RetryError` already is, or move the network-error check into `github_operations`.

pr_info/steps/summary.md:72 — medium — Under "Accepted behaviour changes", the plan drops `Error: Could not access repository (tried <api_base_url>)` and replaces it with a message that has no URL. The URL was added on purpose so that a wrong host (for example GitLab) can be told apart from a missing repository, and the issue does not accept losing it. It only asks to add the reason. Put `repo_identifier.api_base_url` into the `_require_repository` message, for example `Failed to get repository (tried <url>): <reason>`. The message still starts with "Failed to get repository", so the existing `match=` tests keep passing.

pr_info/steps/step_4.md:112 — medium — The adapted "repo unreachable" tests for view and list expect a message without the API base URL, so they would pin the regression above. They currently assert the URL (`test_github_issue_view_not_found_repo_unreachable`, `test_github_issue_list_empty_repo_unreachable`). Keep the URL in the expected text.

pr_info/steps/step_2.md:114 — medium — The issue requires that "a 404 on the repository stays a repository error", but no test covers it. Every unreachable-repository test patches `_get_repository` to return `None`. Add one test where `_github_client.get_repo` raises `GithubException(404)`: `get_issue_or_raise` must then raise `RuntimeError` and not a `GithubException` 404, because `github_read_error` would render that 404 as "Issue #N not found".

pr_info/steps/step_3.md:83 — low — The test needs a `RetryError` that is not a rate limit, but the plan doesn't say how to build one. `format_rate_limit_error` treats a bare `RetryError()` (status unknown) as rate-limit-like, so the test must wrap a `MaxRetryError` whose reason names a 5xx status, as the existing `_retry_error_status` tests do.

pr_info/steps/step_1.md:66 — low — The tests for `BaseGitHubManager._require_repository` (in `base_manager.py`) go into `tests/github_operations/issues/test_raising_reads.py`. That breaks the "tests mirror source structure" rule; they belong next to the existing `tests/github_operations/test_base_manager.py` tests, in a new file if that one is too large.

**Decisions**:

tasks

- pr_info/steps/step_3.md:42 — Do not import `requests`/`requests.exceptions` in `toolset/_github_common.py`, because the `requests_isolation` contract forbids it. Re-export `RequestException` from `mcp_workspace.github_operations` the same way `RetryError` is re-exported, and import it from there. The other option is to move the network-error check into `github_operations`. Update the step text to match.
- pr_info/steps/summary.md:72 — Remove the URL-dropping change from 'Accepted behaviour changes'. Make the `_require_repository` message include `repo_identifier.api_base_url`, e.g. `Failed to get repository (tried <url>): <reason>`, so that it still starts with 'Failed to get repository'. Update step_1.md to match.
- pr_info/steps/step_4.md:112 — Keep the API base URL in the expected messages of the adapted repo-unreachable tests (`test_github_issue_view_not_found_repo_unreachable`, `test_github_issue_list_empty_repo_unreachable`).
- pr_info/steps/step_2.md:114 — Add a test in which `_github_client.get_repo` raises `GithubException(404)`. Assert that `get_issue_or_raise` raises `RuntimeError` (a repository error) and not a `GithubException` 404.
- pr_info/steps/step_3.md:83 — State how the test builds its non-rate-limit `RetryError`: it wraps a `MaxRetryError` whose reason names a 5xx status, like the existing `_retry_error_status` tests do. A bare `RetryError()` is treated as rate-limit-like.
- pr_info/steps/step_1.md:66 — Put the `BaseGitHubManager._require_repository` tests under `tests/github_operations/`, next to `test_base_manager.py`. Use a new file if that one is too large, not `tests/github_operations/issues/test_raising_reads.py`.

**Changes**:

applied
applied
applied
applied
applied
applied
applied
