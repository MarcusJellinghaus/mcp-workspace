# review-plan review log 1

## Round 1 — 2026-12-25

**Findings**:

`pr_info/steps/summary.md:18` — medium — The claim that "an expired response never displaces an open window" needs no special code is wrong in one case: the response lands within 5 s of an open stored window, so the two merge. If its `remaining` is lower or equal, `_merge` (`step_1.md:52`) keeps the new response whole, including its already-passed `reset_at`. Then `_live` either drops that window when another one is open, which loses the low counter for up to 5 s, or keeps it as the only window, so callers see "budget reset" too early. This breaks the issue's constraint "A response that is already expired never displaces an open window". Fix: add a guard in the merge, for example keep the old window (moving only `observed_at`) when `old.reset_at > now >= new.reset_at`, or state the accepted limit explicitly.
`pr_info/steps/step_1.md:90` — medium — No `test_merge_window` row covers an expired response that falls within 5 s of an open window. Add one, e.g. first (100, 3), second (50, 0), start -1, so the row checks that the open window is kept.

**Decisions**:

tasks

- In pr_info/steps/step_1.md (the `_merge` description around line 52), add a guard for expired responses: when the stored window is still open and the new response has already expired (`old.reset_at > now >= new.reset_at`), keep the old window and update only `observed_at`, so an expired response never displaces an open window. In pr_info/steps/summary.md:18, replace the claim that no special code is needed with a short description of this guard.
- In pr_info/steps/step_1.md (the `test_merge_window` table around line 90), add a row for an expired response that lands within 5 s of an open window, e.g. first (100, 3), second (50, 0), start -1. The row must assert that the open window is kept with its original remaining and reset_at.

**Changes**:

applied
applied
applied

## Round 2 — 2026-12-25

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
