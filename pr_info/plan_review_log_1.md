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
