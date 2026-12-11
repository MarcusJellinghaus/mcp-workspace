# review-plan review log 1

## Round 1 — 2026-12-11

**Findings**:

pr_info/steps/summary.md:65 — medium — The plan stores branch CI in `results` under `"branch:<name>"` keys. Issue #479 decided on its own top-level section with its own merge in `save()`. The behaviour is the same and nothing in mcp_coder reads `results`, but the plan still overrides an explicit decision. Either get sign-off recorded on the issue or use the decided layout.

pr_info/steps/summary.md:75 — low — The plan uses inline `problem=` expressions where the issue asks for "a small pure predicate per slot". The issue's module-split list also names "the problem predicate", so `_pr_fetch.py` won't match it. It is a simpler choice, but it differs from the decision and should be acknowledged.

pr_info/steps/step_3.md:22 — low — `_RUNS_PARAMS` sends `"exclude_pull_requests": 1`. The issue says `exclude_pull_requests=true`, and GitHub documents this parameter as a boolean. Use `"true"` so the plan doesn't rely on GitHub accepting `1`. If `1` is ignored, the only cost is a larger payload, but nothing would show it.

pr_info/steps/step_4.md:78 — low — The compat test calls `branch_ci_status("4-fix")` on "a branch whose runs are in the table". The mcp_coder `_RUNS` table that step 3 mirrors only has runs on `1-fix`..`3-fix`. Say that a `4-fix` payload (a branch with no PR) is added to the local table, or use a branch that is already in it.

pr_info/steps/step_1.md:20 — low — The refactoring principles say to move code with `move_symbol` / `move_module`. The step says "Move unchanged" and doesn't name either tool, so the move may be done by hand, which the principles allow only when the tools can't do it.

**Decisions**:

tasks

- pr_info/steps/summary.md:65 (and the steps that implement it): use the layout issue #479 decided on. Store branch CI in its own top-level cache section, not as `"branch:<name>"` keys inside `results`. Give that section its own merge in `save()`, and update the load/save and test descriptions in the affected steps to match.
- pr_info/steps/summary.md:75 (and the step covering `_pr_fetch.py`): replace the inline `problem=` expressions with one small pure predicate function per slot, as the issue requires. Name these predicates in the module-split list, and add a unit test for each predicate to the plan.
- pr_info/steps/step_3.md:22: change `_RUNS_PARAMS` from `"exclude_pull_requests": 1` to `"exclude_pull_requests": "true"` to match the issue and GitHub's documented boolean parameter.
- pr_info/steps/step_4.md:78: in the compat test, state that a `4-fix` runs payload (a branch with no PR) is added to the local `_RUNS` table. Otherwise, change the test to call `branch_ci_status` on a branch already in the table (`1-fix`..`3-fix`).

**Changes**:

applied
applied
applied
applied
applied

## Round 2 — 2026-12-11

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
