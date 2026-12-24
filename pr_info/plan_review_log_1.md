# review-plan review log 1

## Round 1 — 2026-12-24

**Findings**:

I've checked the plan against the issue, the code and the logging library. Report below.

pr_info/steps/step_1.md:60 — medium — The row format is `(remaining, reset offset s)` and has no `limit`. The `search-rollover` row (line 76) needs limit 30 to build both the headers and the expected `RateLimitStatus`, and `used = limit - remaining` depends on it too. Add `limit` to the row tuple, or say that the limit is derived from the resource (`core`→5000, `search`→30).
pr_info/steps/step_1.md:71 — medium — No row covers the "on a tie the new response wins" rule from the issue's Decisions. Within the tolerance, a tie decides which `reset_at` is stored. Add a row such as `tie-drift | core | 100 @ +0 | 100 @ +1 | second`; it pins the `<=` in the ALGORITHM.
pr_info/steps/summary.md:59 — low — "No docs change" skips a release-notes entry. `docs/release-notes.md` records each behaviour change that library users see, and mcp-coder reads this record. Add a one-line entry for the window tolerance and for the dropped traceback and DEBUG lines in `_get_repository` to step 1 / step 2, or say why there is none.

**Decisions**:

tasks

- In pr_info/steps/step_1.md (row format at line 60), add `limit` to the test-row tuple, e.g. `(limit, remaining, reset offset s)`. Update every row to match, including `search-rollover` at line 76 with limit 30. State that the expected `RateLimitStatus` and `used = limit - remaining` are built from that limit.
- In pr_info/steps/step_1.md (row table near line 71), add a tie row inside the tolerance, such as `tie-drift | core | 100 @ +0 | 100 @ +1 | second`. Note that it pins the `<=` comparison in the ALGORITHM, so on a tie the new response's `reset_at` is the one stored.
- In pr_info/steps/summary.md:59, replace 'No docs change' with a plan to add one-line entries to docs/release-notes.md. Step 1 gets an entry for the reset-window tolerance. Step 2 gets an entry for the dropped traceback and DEBUG lines in `_get_repository`. Add each entry to the matching step file.

**Changes**:

applied
applied
applied
applied

## Round 2 — 2026-12-24

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
