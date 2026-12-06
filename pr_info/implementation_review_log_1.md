# review-implementation review log 1

## Round 1 — 2026-12-06

**Findings**:

`src/mcp_workspace/github_operations/issues/issue_branch_candidates.py:64` — low — `_nodes` returns `[]` when a whole `linkedBranches` / `closedByPullRequestsReferences` connection is null or has no readable `nodes` list (a partial GraphQL response). The parser doesn't add an "unreadable" entry for that case, so the "no linked branch and no open PR that closes it" error doesn't say that PR candidates (or linked branches, if that connection was dropped) went unread. If the linked-branch connection were dropped while a PR is readable, resolution would quietly fall through to that PR instead of following the "linked branch first" rule. Fix: record e.g. "linked branches (unreadable)" / "closing PRs (unreadable)" whenever a connection isn't a dict with a `nodes` list.

**Decisions**:

tasks

- In src/mcp_workspace/github_operations/issues/issue_branch_candidates.py (around line 64, `_nodes`), detect when a `linkedBranches` or `closedByPullRequestsReferences` connection is null, isn't a dict, or has no `nodes` list. Record an unreadable entry for it, for example "linked branches (unreadable)" or "closing PRs (unreadable)". Add that entry to the 'no linked branch and no open PR that closes it' error. Do not fall back to a PR candidate when the linked-branch connection is unreadable; surface the unreadable entry so the 'linked branch first' rule still holds.
- Add tests: (1) a null or missing-nodes `linkedBranches` connection with a readable closing PR does not resolve to the PR and reports linked branches as unreadable; (2) a null or missing-nodes `closedByPullRequestsReferences` connection and no linked branch gives an error that says closing PRs were unreadable.

**Changes**:

rebase-needed

**Escalate reason**: rebase
