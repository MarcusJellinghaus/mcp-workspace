# review-plan review log 1

## Round 1 — 2026-12-06

**Findings**:

`pr_info/steps/step_4.md:70` — medium — The integration test reads `/issues/{n}/events` right after creating, unlabeling, closing and reopening the issue. GitHub's events endpoint can lag behind those writes, so a single read can miss events and the test will fail intermittently. Fix: poll for a short, bounded time until all four events appear before asserting the order. Also confirm the `"test"` label exists in the integration repo, or use a label that is known to exist there.

`pr_info/steps/step_5.md:61` — low — The test for reading a cached `prs.json` entry that has no `approvals` key goes into `tests/github_operations/test_pr_feedback_approvals.py`. That test exercises `caching/pull_requests.py`, and the planning principle is that test files mirror source files. Put it with the other PR-cache tests under `tests/github_operations/caching/`.

**Decisions**:

tasks

- In pr_info/steps/step_4.md (around line 70), change the integration test so it polls `/issues/{n}/events` for a short, bounded time (e.g. a few retries with a small sleep and an overall timeout) until all four events (labeled/unlabeled, closed, reopened) appear, and only then asserts their order. Also state that the test must use a label that already exists in the integration repo, or create the `"test"` label during test setup if it is missing.
- In pr_info/steps/step_5.md (around line 61), move the test for a cached `prs.json` entry with no `approvals` key out of `tests/github_operations/test_pr_feedback_approvals.py`. Put it in the PR-cache test file under `tests/github_operations/caching/` that mirrors `caching/pull_requests.py`.

**Changes**:

applied
applied
applied

## Round 2 — 2026-12-06

**Findings**:

`pr_info/steps/step_5.md:38` — medium — If page 1 of the GraphQL reply has both data and an error, `_request_review_page` returns both, and the error can null out `latestOpinionatedReviews`. `_parse_approvals`, copying `_parse_changes_requested`, then returns `[]`, so `approvals: []` reads as "not approved". The issue says missing means unknown. Fix: have `_parse_approvals` return `None` when `latestOpinionatedReviews` is null or missing (`_collect_pr_feedback` already leaves the key out for `None`), and change the test at `step_5.md:59` from expecting `[]` to expecting `None`.
`pr_info/steps/step_2.md:66` — medium — The GraphQL and search tests call the faked `__requestRaw` directly with a `/graphql` or `/search/issues` URL. That proves nothing about whether PyGithub's GraphQL and search calls actually go through the wrapper, which the issue asks the tests to check. Fix: make the calls through the client — `client.requester.graphql_query(...)` (or `requestJsonAndCheck("POST", requester.graphql_url, ...)` as `fetch_review_data` does) and an iterated `client.search_issues(...)` — with the fake returning a valid JSON body and the matching `x-ratelimit-resource`.
`pr_info/steps/step_1.md:48` — low — `observed_at = _now()` is taken outside `_lock`. If two threads record the same `reset` at once, the write with the lower `remaining` replaces the whole record and can bring back an older `observed_at`. The issue says `observed_at` must take the newer observation. Fix: call `_now()` inside the lock, or set `observed_at` to the later of the old and new values in `_merge`.

**Decisions**:

tasks

- In pr_info/steps/step_5.md (around line 38), make `_parse_approvals` return `None` when `latestOpinionatedReviews` is null or missing, for example when page 1 of the GraphQL reply has both data and an error. It must not return `[]`. State that `_collect_pr_feedback` then leaves the `approvals` key out, so a missing key means unknown. Change the test at step_5.md:59 to expect `None` instead of `[]` for this case.
- In pr_info/steps/step_2.md (around line 66), make the GraphQL and search tests go through the client instead of calling the faked `__requestRaw` directly. For GraphQL, call `client.requester.graphql_query(...)` or `requestJsonAndCheck("POST", requester.graphql_url, ...)` as `fetch_review_data` does. For search, iterate `client.search_issues(...)`. The fake must return a valid JSON body and the matching `x-ratelimit-resource` header, so each test shows the call actually passes through the rate-limit wrapper.
- In pr_info/steps/step_1.md (around line 48), stop `observed_at` from going backwards when two threads record at the same time. Either call `_now()` inside `_lock`, or have `_merge` set `observed_at` to the later of the old and new values, so the merged record always keeps the newer observation time.

**Changes**:

applied
applied
applied
applied

## Round 3 — 2026-12-06

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
