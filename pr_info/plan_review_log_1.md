# review-plan review log 1

## Round 1 — 2026-12-02

**Findings**:

`pr_info/steps/step_1.md:93` — low — The closer algorithm doesn't say what happens when a closer is a PR or commit but its `repository` (or `nameWithOwner`) is null. Line 88 skips closing-PR nodes that have no repository, but the closer path has no such guard. An implementer could treat it as this repo and print a wrong `Closed: completed by PR #N`. Fix: specify `closer=None` (giving `Closed: completed`) in that case, and add that case to the closer tests at lines 114-116.

**Decisions**:

tasks

- In pr_info/steps/step_1.md around line 93, specify in the closer algorithm that when the closer is a PR or commit whose `repository`/`nameWithOwner` is null, it sets `closer=None` so the output is `Closed: completed`. This matches the null-repository guard for closing-PR nodes at line 88. Add this case to the closer test list at lines 114-116.

**Changes**:

applied
applied

## Round 2 — 2026-12-02

**Findings**:

`pr_info/steps/step_1.md:81` — medium — The plan follows the issue in assuming that `repository.issue(number: <PR number>)` returns a null `issue` with no `errors`. I could not verify that here. My understanding (not tested) is that GitHub GraphQL returns `issue: null` together with a `NOT_FOUND` error at path `["repository","issue"]` ("Could not resolve to an Issue with the number of N"). If so, the rule `issue is None and errors → None` makes a PR number render `PR: unknown (lookup failed)`, but the issue requires "no line". The not-found check runs before the lookup, so the issue always exists at this point. Fix: when `issue` is null and every error is `NOT_FOUND` on that path, return `IssuePRs()`. Add that case to the tests at `step_1.md:127`, and keep the existing "issue null, no errors → `IssuePRs()`" case.

**Decisions**:

tasks

- In pr_info/steps/step_1.md around line 81, change the lookup rule so that when `issue` is null and every GraphQL error is `NOT_FOUND` at path `["repository","issue"]`, the result is `IssuePRs()` (no line printed) and not the lookup-failed result. Other errors still give `None`. In the tests at step_1.md:127, add a case for issue null with a NOT_FOUND error at that path, giving `IssuePRs()`. Keep the existing case where issue is null with no errors, also giving `IssuePRs()`.

**Changes**:

applied
applied

## Round 3 — 2026-12-02

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
