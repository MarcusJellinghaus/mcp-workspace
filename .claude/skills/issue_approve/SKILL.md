---
description: Approve issue to transition to next workflow status
disable-model-invocation: true
argument-hint: "<issue-number> [--repo owner/repo]"
allowed-tools:
  - mcp__mcp-workspace__github_issue_view
  - mcp__mcp-workspace__git
  - mcp__mcp-workspace__github_issue_set_status
  - mcp__mcp-workspace__get_reference_projects
  - mcp__mcp-workspace__read_file
---

# Approve Issue

Approve the current issue to transition it to the next status in the workflow.

## Resolve Issue Number

The user may provide an issue number as the argument (available as `$ARGUMENTS`).
If no issue number is provided:
1. Check if the issue number is known from prior `/issue_analyse` or `/issue_create` in this conversation
2. Read `.vscodeclaude_status.txt` and extract the issue number from the `Issue #NNN` line
3. If still unknown, ask the user

## Cross-Repo Issues

- If `--repo owner/repo` was given, compare it with `origin` (`mcp__mcp-workspace__git`,
  command `ls_remote`, args `["--get-url", "origin"]`). Normalise both: accept
  `https://github.com/owner/repo` and `git@github.com:owner/repo` forms, drop a trailing
  `.git`, compare case-insensitively.
- Match → ignore `--repo` entirely; follow the normal (workspace) path.
- No match (or no `origin`) → cross-repo. Call `mcp__mcp-workspace__get_reference_projects()`
  and pick the entry whose `url` normalises (as above) to `owner/repo`. Use its `name` as
  `reference_name` on every GitHub tool call. Entries with a null `url` never match.
- No matching entry → stop and report "not a reference project". There is no other route.

## Instructions

1. Fetch the issue to confirm it exists:
   Call `mcp__mcp-workspace__github_issue_view` with the issue number (plus `reference_name`
   for cross-repo). Cross-repo only: success means the output starts with `# #<number>: `,
   or is `# #<number>` followed by a newline (untrusted author; proceed normally). Anything
   else → "approval failed: <result>".

   Note its status labels (labels prefixed `status-`) — step 3 uses them, with the
   `Blocked by:` line, to pick the target and the `from_status` value.

2. Validate that the issue is ready for approval:
   - Issue has been analyzed/discussed
   - Requirements are clear
   - No blocking questions remain

   If any check fails, stop and report — do not approve.

3. **Promote.**

   | current | next | next when blocked |
   |---|---|---|
   | `status-01:created` | `status-02:awaiting-planning` | `status-01b:analysed-awaiting-blocker` |
   | `status-01b:analysed-awaiting-blocker` | `status-02:awaiting-planning` | `status-01b:analysed-awaiting-blocker` |
   | `status-04:plan-review` | `status-05:plan-ready` | — |
   | `status-07:code-review` | `status-08:ready-pr` | — |
   | `status-11q:issue-your-turn` | `status-02:awaiting-planning` | `status-01b:analysed-awaiting-blocker` |

   The table mirrors `promotes_to` / `promotes_to_when_blocked` in mcp-coder's `labels.json`
   (a test keeps them equal); it is kept here because the skill runs in repos without that
   file.

   - Issue carries `Epic` (any case) → don't promote; report
     "not approved: label <name> replaces the status". This label mirrors
     `"ignore_status": true` in mcp-coder's `labels.json` (a test keeps them equal).
   - More than one status label → don't promote; report "nothing to approve (multiple
     status labels: X, Y)".
   - Current status not in the table (including no status label) → don't promote; report
     "nothing to approve".
   - **Pick the target.** If "next when blocked" is `—`, the target is next. Otherwise read
     the `Blocked by:` line from step 1; each readable blocker shows `#N (open)` /
     `owner/repo#N (closed)`.
     - No `Blocked by:` line, or every listed blocker `(closed)` with no unreadable ones →
       target = next.
     - At least one listed blocker `(open)`, even with `(+K not readable)` → target = next
       when blocked; remember the open blockers.
     - No listed blocker open but some unreadable (`(+K not readable)`,
       `none readable (N total)`) → don't change the status. Report "not approved: blockers
       not readable (`<line>`) — a human must resolve" and stop.
     - `unknown (lookup failed)`, or only `N total` (rate-limited) → don't change the
       status. Report "not approved: blocker lookup failed (`<line>`)" and stop.
     - Other ignore labels (`blocked`, `wait`, …) never change the target.
   - Target equals current (`status-01b` still blocked) → don't call; report "not promoted:
     still blocked by <open blockers>".
   - Otherwise call
     `mcp__mcp-workspace__github_issue_set_status(number=<issue_number>, status=<target>, from_status=<current>)`,
     plus `reference_name` for cross-repo issues only.
     Do **not** also comment `/approve` — the Action would race this call.

4. **Report** the issue number and the outcome:

   | `github_issue_set_status` result | Report |
   |---|---|
   | starts with `Issue #N status:` (a trailing `Note: issue #N is closed.` is still success) | `<current> → <target>`, with ` (blocked by #N, …)` appended when the target is the "next when blocked" one |
   | starts with `Status of issue #N not changed:` (guard refused) | "not approved (current status X)" — stop |
   | contains `Label` … `not found` | retry the same call once with `refresh_labels=True`; if the retry succeeds, report as success, otherwise "approval failed: <result verbatim>" — stop |
   | anything else (e.g. `Error:`) | "approval failed: <result verbatim>" — stop; no `/approve` fallback |

   If the call prompts, is refused or fails, stop and report — never fall back to Bash.

   Not-called outcomes are reported as stated in step 3.

**Note:** This skill has `disable-model-invocation` — it can only be run by the user typing `/issue_approve`. If you need this skill as a follow-up, tell the user: "Please run `/issue_approve` to proceed."
