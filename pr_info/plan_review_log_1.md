# review-plan review log 1

## Round 1 — 2026-12-21

**Findings**:

`pr_info/steps/summary.md:48` — medium — Steps 1 and 2 are each a one-line edit for the same rule (add the `external-markers` entry, then document it in CLAUDE.md). Under the knowledge base's "Merge tiny or intertwined steps" principle they should be one step and one commit.
`pr_info/steps/step_1.md:50` — low — No step checks the first acceptance item ("`test@unattended` no longer selects `github_integration`"). The plan only notes it shows up later in `test@unattended`'s group list. Add an exit check to the step, such as `check_instructions.unattended` showing `markers=["not github_integration"]`.

**Decisions**:

tasks

- Merge steps 1 and 2 into a single step (one commit): adding the `external-markers` entry and documenting the rule in CLAUDE.md. Update pr_info/steps/summary.md to list the merged step, combine the content of step_1.md and step_2.md into step_1.md, delete step_2.md, and renumber any later steps and their references.
- In the merged step file, add an exit check for the first acceptance item: `check_instructions.unattended` (the `test@unattended` group selection) shows `markers=["not github_integration"]`, so `github_integration` is no longer selected.

**Changes**:

applied
applied
applied
