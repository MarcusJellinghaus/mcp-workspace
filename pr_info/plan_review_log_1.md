# review-plan review log 1

## Round 1 — 2026-11-30

**Findings**:

pr_info/steps/step_5.md:12 — medium — Step 5 puts too much in one TDD commit: the trigger query, `_needs_temp_index`, the temp-index route, the merge/cherry-pick guard, the full `commit_paths` docstring rewrite, updates to every mocked sequence, 14 integration cases and the unit tests. Split it so each step can be finished in one pass. For example, make the `MERGE_HEAD`/`CHERRY_PICK_HEAD` guard and its cases 6–7 a separate step after the route; the state between the two steps is solid.
pr_info/steps/step_5.md:105 — low — The issue specifies these failure paths but no test is planned for them: a `rev-parse --verify` failure that isn't the unborn case → `commit_failed`; a trigger-query failure → `commit_failed` with its stderr and returncode; a failed real-index `reset` after a successful commit → `success=True` plus a warning. A mocked `commits.run_git_raw` sequence makes each one a cheap test.
pr_info/steps/step_2.md:55 — low — The new `rev_parse --verify` and `hash_object -t tree --stdin` calls leave out `literal_paths=True`. The issue requires it on every new git call (implementation approach, "Every new git call"). It changes nothing here, but the plan should follow the stated rule or say why it doesn't.

**Decisions**:

tasks

- Split pr_info/steps/step_5.md into two steps: keep the trigger query, `_needs_temp_index`, the temp-index route, the `commit_paths` docstring rewrite, the mocked-sequence updates and their integration/unit tests in step 5. Move the `MERGE_HEAD`/`CHERRY_PICK_HEAD` guard and integration cases 6–7 into a new step that follows it (renumber later steps and update any cross-references, e.g. in TASK_TRACKER.md).
- In the step plan's test section (pr_info/steps/step_5.md around line 105), add mocked `commits.run_git_raw` unit tests for three failure paths: (a) a `rev-parse --verify` failure that is not the unborn-HEAD case returns `commit_failed`; (b) a trigger-query failure returns `commit_failed` with its stderr and returncode; (c) a failed real-index `reset` after a successful commit returns `success=True` with a warning.
- In pr_info/steps/step_2.md (around line 55), pass `literal_paths=True` to the new `rev_parse --verify` and `hash_object -t tree --stdin` calls. This follows the issue's rule that every new git call sets it.

**Changes**:

applied
applied
applied
applied

## Round 2 — 2026-11-30

**Findings**:

`pr_info/steps/step_5.md:110` — low — `test_rev_parse_failure_is_commit_failed` tests the non-unborn `rev-parse --verify` failure, but that code (`_base_tree`) is written in step 2. Move the test to step 2's mocked tests, with step 2's call order (status, rev-parse), so step 2 tests the code it adds. Step 5 then only inserts the trigger response, which isn't needed here because the call stops at rev-parse.

**Decisions**:

tasks

- Move `test_rev_parse_failure_is_commit_failed` out of pr_info/steps/step_5.md (around line 110) and into step 2's mocked tests in pr_info/steps/step_2.md. Write it against step 2's call order: status, then rev-parse with a non-unborn failure, expecting `commit_failed`. Then remove it from step 5's test list.

**Changes**:

applied
applied

## Round 3 — 2026-11-30

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
