---
description: Analyse GitHub issue requirements, feasibility, and implementation approaches
argument-hint: "<issue-number> [--repo owner/repo]"
allowed-tools:
  - mcp__mcp-workspace__github_issue_view
  - mcp__mcp-workspace__git
  - mcp__mcp-workspace__read_file
  - mcp__mcp-workspace__list_directory
---

# Analyse GitHub Issue

Fetch a GitHub issue and analyze its requirements, feasibility, and potential implementation approaches.

## Resolve Issue Number

The user may provide an issue number as the argument (available as `$ARGUMENTS`).
If no issue number is provided:
1. Read `.vscodeclaude_status.txt` and extract the issue number from the `Issue #NNN` line
2. If the file doesn't exist or has no issue number, ask the user

Fetch the issue using `mcp__mcp-workspace__github_issue_view`.

**Read linked issues first.** If the issue points to an epic, design doc, dependencies, or sibling issues, read those before analysing — it may not be self-contained, and any "read first" note is mandatory.

## Cross-repo

Applies when `--repo owner/repo` is given in `$ARGUMENTS` or in the launch prompt:

- Resolve it as in the "Cross-Repo Issues" section of `.claude/skills/issue_approve/SKILL.md`.
- Read the issue with `reference_name`.
- Read the other repo's code with `mcp__mcp-workspace__list_reference_directory`,
  `mcp__mcp-workspace__read_reference_file`, `mcp__mcp-workspace__search_reference_files`,
  and `mcp__mcp-workspace__git` with `reference_name`.
- Probes run only in this workspace, so label cross-repo findings analytical.
- Base-branch check: `mcp__mcp-workspace__git` command `ls_remote` with `reference_name`.

## Instructions

Analyze the issue:

Can we discuss this requirement / implementation idea and its feasibility?
Please also look at the code base to understand the context (using the different tools with access to the project directory).
Do not provide code yet!

At the end of our discussion, I want to have an even better issue description.

**Decision-awareness:**
If the issue contains a `## Decisions` section, read it carefully:
- Do NOT re-ask topics that are already decided. Focus on aspects not yet covered.
- If any existing decision seems risky or questionable given what you see in the code, briefly note the concern — but don't block on it.

**Constraints identification:**
During the discussion, actively identify constraints and rationale — the "why" behind decisions, non-obvious gotchas, things that downstream steps (`/create_plan`, `/implement`) need to know. These will be captured in the issue via `/issue_update`.

**Base Branch Handling:**
If the issue contains a `### Base Branch` section:
- Display the specified base branch prominently
- Verify the branch exists using: call `mcp__mcp-workspace__git` with command `"ls_remote"` and args `["--heads", "origin", "<branch-name>"]`
- If the branch does NOT exist, show a clear warning:
  "⚠️ Warning: Base branch 'X' does not exist on remote. Branch creation will fail."
- Continue with the analysis (non-blocking error)

**Focus on:**
- Understanding the problem/feature request
- Technical feasibility
- Potential implementation approaches
- Questions that need clarification
- Impact on existing code
- Measure before deciding: a question that rests on runtime behaviour (speed, startup time,
  resource use) gets a scratch test that times every variant inside one serial run — parallel
  runs are noisy. Report what was measured; if it could not be measured, say so.
- New dependency for its own implement run: if the issue adds a package, extra or system
  library that its own tests need on CI or build executors, report a dependency finding
  ("needs a dependency its own implement run lacks").
- Timing assertions: a test with a time bound asserts it only in serial runs (not inside
  parallel workers), and without coverage instrumentation or with headroom for it; its
  functional checks always run.
- Sibling code named in the text: each symbol, column or module the issue uses from an
  **open** sibling issue makes that sibling a native blocker ("Blocked by"), not just a
  mention. From a merged sibling, check that its code is on the base branch.
