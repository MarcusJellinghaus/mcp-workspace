# review-plan review log 1

## Round 1 — 2026-12-08

**Findings**:

pr_info/steps/step_3.md:29 — low — The new smoke step `git(command="describe", args=["--tags", "--long", "HEAD"])` fails with "No names found" in a clone with no reachable tags, and the step has no skip condition. Either add `--always` or add a skip note like the one for step 8.
pr_info/steps/step_3.md:27 — low — The acceptance criterion "Both commands work with `reference_name`" has no automated test and no smoke step. The plan drops the After-merge `reference_name="mcp-workspace"` call from Test 2.1 because that section has no network. Test 1.13, the reference section that needs network, could take it as one extra step.

**Decisions**:

tasks

- In pr_info/steps/step_3.md:29, change the smoke step to `git(command="describe", args=["--tags", "--long", "--always", "HEAD"])` so it still succeeds in a clone with no reachable tags.
- In pr_info/steps/step_3.md, add one smoke step to Test 1.13, the reference section that has network access. The step runs `describe` and the reflog-walking `log -g` with `reference_name="mcp-workspace"`. Name the step as the check for the acceptance criterion 'Both commands work with `reference_name`'.

**Changes**:

applied
applied
applied
