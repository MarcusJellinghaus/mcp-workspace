# review-plan review log 1

## Round 1 — 2026-12-25

**Findings**:

pr_info/steps/step_2.md:108 — medium — The rule table has no row for a cached unblocked issue on an incomplete page (`not blocked | young | ([5], False) | yes`). Without it, nothing pins that a newly blocked issue on a failed, truncated or incomplete page is still re-read, as it is today. An implementation that checks `complete` before the newly-blocked branch would pass every listed row.
pr_info/steps/step_1.md:42 — low — HOW changes only the caller. The `search_blocked_numbers` docstring still says a failure "returns ``[]``" and its Returns section describes a plain list, and no step updates it to `BlockedSearch([], False)`, the completeness flag and the incomplete case.
pr_info/steps/step_2.md:129 — low — The two-refreshes test sets no `list_sub_issue_refs` return value for the run-1 re-list of parent #1. It also seeds `_listed_parent(1)` with `sub_total=1` while #2 and #3 both name #1 as parent. Give the expected refs (`[_ref(2), _ref(3)]`) and matching parent counts, so run 2's "no parent listing" assertion doesn't depend on mock defaults.
pr_info/steps/step_3.md:1 — low — Step 3 is a five-bullet release-notes edit with no code. Per the planning principles ("merge tiny steps"), fold it into step 2's commit next to the docstring and warning-text updates.

**Decisions**:

tasks

- In pr_info/steps/step_2.md near line 108, add a rule-table row for a cached unblocked issue on an incomplete page (`not blocked | young | ([5], False) | yes`), plus a matching test case. The test must show that a newly blocked issue on a failed, truncated or incomplete page is still re-read, so an implementation that checks `complete` before the newly-blocked branch fails it.
- In pr_info/steps/step_1.md near line 42, add to HOW an update of the `search_blocked_numbers` docstring: a failure returns `BlockedSearch([], False)`, the Returns section describes the `BlockedSearch` result and its completeness flag, and the incomplete-page case is documented.
- In pr_info/steps/step_2.md near line 129, change the two-refreshes test: set the `list_sub_issue_refs` return value for the run-1 re-list of parent #1 to `[_ref(2), _ref(3)]`, and seed `_listed_parent(1)` with a `sub_total` that matches the two children (#2 and #3), so run 2's 'no parent listing' assertion doesn't depend on mock defaults.
- Fold step 3 (release-notes edit) into step 2: move its bullets into step_2.md next to the docstring and warning-text updates, delete pr_info/steps/step_3.md, and update any step references or the task tracker to match.

**Changes**:

applied
applied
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
