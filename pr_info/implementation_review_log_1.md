# review-implementation review log 1

## Round 1 — 2026-12-03

**Findings**:

`src/mcp_workspace/toolset/_github_common.py:347` — low — `blocked_markers` treats any exception raised inside its `try` as a rate limit and sets `stopped = True`. `dependency_refs` already swallows non-rate-limit API errors, but the `try` also covers the `child.repository_url` read at line 342, which can make a lazy GET and fail. Such a failure would turn every later sub-issue row into a count-only marker, but only a rate limit should stop further lookups. Fix: read `child.repository_url` outside this `try`, or catch its errors separately.

**Decisions**:

tasks

- In src/mcp_workspace/toolset/_github_common.py `blocked_markers` (around lines 342-347), move the `child.repository_url` read out of the rate-limit `try` block, or wrap it in its own try/except. A failure there must affect only that row and must not set `stopped = True`. Only a rate limit should stop later dependency lookups. Add a test where reading `repository_url` raises a non-rate-limit error, and check that later sub-issue rows still get their full dependency lookups.

**Changes**:

applied
applied

## Round 2 — 2026-12-03

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
