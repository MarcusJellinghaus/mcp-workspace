# review-implementation review log 1

## Round 1 — 2026-12-22

**Findings**:

src/mcp_workspace/github_operations/issues/graphql_reads.py:230 — medium — If GitHub returns a partial answer where `closedByPullRequestsReferences` is null with an error, `_parse` reads it as "no PRs", so the view shows nothing or "none" instead of "PR: unknown (lookup failed)". The issue requires a null part with an error to show "unknown". The blocker and branch parts handle this; the PR part does not, and no test covers it (`test_partial_graphql_answer` only nulls `blockedBy`).
src/mcp_workspace/toolset/checks.py:85 — medium — `check_branch_status` imports the GitHub modules (`branch_status_target`, `branch_status`) without taking the lock in `preload_github_modules`. Its import runs partly on the event loop and partly in its own worker thread. GitHub tools now also run in worker threads, so a first `check_branch_status` sent alongside a first GitHub tool in a fresh process can still fail with "partially initialized module". The fresh-process test only covers `get_base_branch` + `github_issue_view`.

**Decisions**:

tasks

- In src/mcp_workspace/github_operations/issues/graphql_reads.py around line 230, make `_parse` handle a null `closedByPullRequestsReferences` the same way it handles null blocker/branch parts: when that part is null and the response carries an error for it, mark the PR part as unknown so the view renders "PR: unknown (lookup failed)" rather than "none" or nothing. Add a test like `test_partial_graphql_answer` where `closedByPullRequestsReferences` is null with an error, and assert the view shows the unknown/lookup-failed text.
- In src/mcp_workspace/toolset/checks.py around line 85, have `check_branch_status` import its GitHub modules (`branch_status_target`, `branch_status`) under the same lock `preload_github_modules` uses, or call `preload_github_modules` before the import, so the import cannot race with a GitHub tool's import in a worker thread. Extend the fresh-process test to send a first `check_branch_status` alongside a first GitHub tool call and assert neither fails with "partially initialized module".

**Changes**:

applied
applied
applied

## Round 2 — 2026-12-22

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
