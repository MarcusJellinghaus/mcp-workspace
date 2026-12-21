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

## Round 2 — 2026-12-21

**Findings**:

`pr_info/steps/step_1.md:101` — high — The blocked trigger doesn't match how the exit check actually fails. The installed mcp-tools-py (`C:\Jenkins\environments\mcp-coder-dev\.venv`) has no `external-markers` support. `PythonToolkit(config)` still accepts the config through the `mcp_coder_utils.toolkit.Toolkit` base constructor, and its `prompt_fragments()` ignores it. So the probe fails at `assert "not github_integration" in text`, not at construction. The "does not accept the config" condition never fires, so the implementer will either try to "fix" a correct config or commit with a failing exit check. Fix: write to `pr_info/.blocked.txt` and stop when that assertion fails while the config assertion passes. Alternatively, have the probe import `mcp_tools_py.toolkit_pytest.EXTERNAL_MARKERS_KEY` first, and treat an ImportError as "older mcp-tools-py installed, reinstall".

**Decisions**:

tasks

- In pr_info/steps/step_1.md (around line 101), change the blocked trigger so it matches the real failure mode. An older mcp-tools-py still accepts the config in the `PythonToolkit(config)` constructor but ignores it in `prompt_fragments()`. Specify that when the config assertion passes and `assert "not github_integration" in text` fails, the implementer writes the reason (installed mcp-tools-py lacks `external-markers` support; reinstall needed) to `pr_info/.blocked.txt` and stops. They must not change the config and must not commit. Drop the 'does not accept the config' condition.

**Changes**:

applied
applied

## Round 3 — 2026-12-21

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
