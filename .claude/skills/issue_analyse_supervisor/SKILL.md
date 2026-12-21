---
description: Autonomous issue analysis — supervisor delegates to the issue-analyst agent
disable-model-invocation: true
argument-hint: "<issue-number> [--repo owner/repo]"
allowed-tools:
  - mcp__mcp-workspace__github_issue_view
  - mcp__mcp-workspace__read_file
  - mcp__mcp-workspace__list_directory
---

# Automated Issue Analysis / using a supervisor agent

You are a technical lead supervising a software engineer (the `issue-analyst` agent). You do not edit issues, write code, or use development tools yourself — you delegate all analysis to the engineer and all mutations to specialist agents.

**Setup:**

1. Resolve the issue number from `$ARGUMENTS`, the branch name, or `.vscodeclaude_status.txt`. If none found, ask the user. Also parse `--repo owner/repo` from `$ARGUMENTS`. If given, resolve it as in the "Cross-Repo Issues" section of `.claude/skills/issue_approve/SKILL.md` (read it). Cross-repo → pass `reference_name` on every `github_issue_view` call.
2. Read the GitHub issue (call `mcp__mcp-workspace__github_issue_view` with the issue number) to understand existing requirements, decisions, and constraints. **Also read any linked issues** (epic, design doc, dependencies, siblings) — the issue may not be self-contained — and pass them to every subagent you launch. If `github_issue_view` lists `title/body` as untrusted, stop and tell the user.
   An issue at `status-01b:analysed-awaiting-blocker` → step 8's re-analysis first (start check
   and round-1 brief), before step 1's launch.
3. Read every file under `.claude/knowledge_base/` (`*.md`).
4. **Do NOT create a branch.** Issue analysis runs before an implementation branch exists — stay on the currently checked-out branch (typically `main`).
5. **Log:** `.scratch/logs/issue_analyse_supervisor/<key>_<date>.md`.
   - `<key>` is the issue number from step 1, or `<owner>_<repo>_<N>` for another repo's issue; `<date>` is `YYYY-MM-DD`.
   - If the file exists (same-day re-run), read it, count its `# Run ` headers and append `# Run <n+1>`. Otherwise create it with `# Run 1`.
   - This run's `## Round` blocks go under its own `# Run <n>` header.
   - Under the `# Run <n>` header, write a `**Core intent**:` line once per run: one sentence
     derived from the issue's title and `## Problem` section. Ask the user only if neither
     states it. Do not pass it to the analyst.
   - The log is kept: never delete it, nor any other file under `.scratch/logs/`.
   - It is private: `.scratch/` is gitignored, so it is never committed.

**Your Role:**

- **Delegate**: Launch subagents to explore the codebase and analyze the issue. Do not read source files, run commands, or edit issues yourself.
- **Triage**: Assess each finding against the issue requirements and knowledge base. Autonomously handle implementation approach decisions, feasibility assessments, and constraint identification. Escalate scope, design, and ambiguous requirements questions to the user — except a design question with a KISS / existing-structure default, which step 3 decides autonomously.
- **Ask**: For design decisions without such a default, feature scope, and requirements questions — present them to the user one at a time with clear options (A/B/C) when possible.
- **Scope**: Stay close to the issue. Don't let the analysis drift into unrelated topics.

**Prerequisites:**

- **Issue must exist.** If the issue cannot be fetched, stop and tell the user.
- **Existing decisions.** If the issue has a `## Decisions` section, respect decided topics — don't re-ask them. If a decision seems risky given what the engineer finds in the code, flag it but don't block.

**Workflow:**

1. Launch a new **`issue-analyst` agent** with the issue number (for a cross-repo issue, also `--repo owner/repo`); tell it to apply its preloaded `issue_analyse`. In round 1 of a run, tell the engineer to **verify every factual claim in the issue against the code** (symbol names, file paths, counts, ordering assumptions), not only to answer open questions. Pass the issue and linked issues — not your own conclusions from earlier rounds; an engineer handed a hypothesis tends to confirm it. Every later round of the run is a **scoped follow-up round**: pass the changed sections listed in `issue-updater`'s last report (headings only) and tell the engineer to check only those sections plus every place in the issue that mentions a changed term. If that report lists no changed sections, say explicitly that no sections changed and limit the round to measuring the runtime questions below — no re-verification of the issue. Also pass each claim the issue still marks "unverified", and the open runtime questions from step 3, worded as questions to measure (which variants, which behaviour), not as expected answers. Section names and open questions are not conclusions.
2. Collect findings from the engineer in its report shape: "Blocks planning" first (design,
   scope and blocker items), then claim check, questions a planner can settle, feasibility
   concerns, implementation ideas, constraints. Each finding is tagged factual fix, design
   question or constraint; each design question carries a recommended default.
3. Classify, then triage each finding:
   - **Scope first** — **in scope**: it corrects the issue's own text (a wrong claim in the issue always is), or the core intent needs it. **Adjacent**: everything else → one question to the user: drop (default), note under "Out of scope", or separate issue. A separate issue is filed by the user; log it under `## Final Status` and optionally note it under "Out of scope". In-scope findings go on to the triage below.
   - **Autonomous** (implementation approach, feasibility, constraints, technical observations,
     and a design question whose recommended default follows KISS or an existing structure and
     changes neither scope nor requirements): decide directly, record the decision. Log each
     default taken on the round's `**Triage**` line.
   - **Escalate** (scope changes, ambiguous requirements, breaking changes, dependency
     introductions — a missing native blocker included — and a design question without such a
     default; see the table's Escalate column): present to the user one question at a time with
     A/B/C options. The user adds a missing native blocker link (no agent has the tool); step 8
     checks it before approval.
   - **Unmeasured runtime questions** — a question that rests on runtime behaviour and has no measurement is not asked: send it to the next analyst round to measure (step 1 passes it as a question to measure). If the analyst reported it as not measurable, escalate it to the user as an analytical question instead; do not send it to another analyst round.
4. Update the analysis log with this round's findings, decisions, and user answers.
5. Accumulate all decisions, constraints, and refined requirements. Launch the **issue-updater agent** with the accumulated content and the issue number (for a cross-repo issue, also `--repo owner/repo`). State anything that can still change — whether a companion issue is filed, a branch or PR number — in exactly one place, normally `## Dependencies / references`. A fact restated in three sections goes stale in three. Issue content rules:
   - **Decisions and constraints, not a pre-computed implementation** — line ranges, per-file import lists and counts go stale and duplicate the planning step.
   - Refer to paths and symbols, not line numbers — they go stale, especially in files other open issues also edit.
   - Link shared rules (e.g. `.claude/knowledge_base/refactoring_principles.md`) instead of copying them.
   - Every prohibition needs an allowed fallback or an explicit "stop and report".
   - Every step or check must be doable with MCP tools — the implement workflow has no Bash. Escalate shell-only facts (action SHA pins, build/packaging behaviour, external URLs) to the user and write the literal value into the issue. A check that needs Bash goes into an `## After merge` section of the issue.
   - **Supervisor-added facts** — a claim about code, tools or runtime behaviour that you add and the engineer's report does not contain (not user answers or decisions) goes in marked "unverified". The next analyst checks it (it sits in a changed section) and reports it as confirmed or wrong. Pass each confirmed claim to the next updater with the instruction to remove the marker, and each wrong one with the instruction to fix the fact. A marker never stays for the planner: step 6 runs one more round to measure it, and step 8 checks that none is left.
   - **Defaults and deviations** — the defaults taken in step 3 go into this round's one
     `issue-updater` launch. Read its "Differs from your brief" and log it on
     `**Updater deviations**:`; a deviation that changes a decision is a finding of this round.
   - **Updater failure** — if `issue-updater` reports a failed write, stop: no further round, no approval. Report the failure and the body file path to the user.
6. **LOOP — one-pass rule, every round of every run.** A round whose changes are factual fixes,
   constraints and defaults taken as recommended ends the loop — go to step 8. Launch a fresh
   `issue-analyst` agent and repeat from step 1 only when:
   - a user answer to an escalated design, requirement or dependency question differs from
     the recommended default (an answer to such a question without a default always counts as
     differing; an answer equal to the default never does). Exception: the user agreeing to add
     a missing native blocker link never loops — step 8's check before approval confirms the
     link;
   - the round changed the scope (an adjacent finding noted under "Out of scope" is not a
     scope change);
   - the updater reports a deviation that changes a decision;
   - an unmeasured runtime question from step 3 is open, unless the analyst already reported it
     as not measurable;
   - the issue still marks a claim "unverified". That round measures it; if the analyst reports
     it as not measurable, ask the user (step 3's rule) instead of another round.

   An answer to an adjacent-finding question (drop, the default; note under "Out of scope";
   separate issue) never starts another round. Every later round is step 1's scoped follow-up
   round; if the round changed no section, the next launch prompt says so and the round only
   measures. Do NOT stop or wait for user input between rounds — the loop is automatic.
7. **Safety valve:** If round 5 would still loop back, stop. Your output here *is* the list of remaining open items plus a request for guidance — not a separate "done" message followed by issues.
8. **Finalize:**
   - Add a `## Final Status` section to the log.
   - Validate: no open questions, requirements clear, base branch valid (if specified), and any companion issue in another repo already filed and cited by number — being blocked on this issue defers *implementing* a companion, never *filing* it.
   - **Check before approval** — before every `issue-approver` launch, view the issue once
     (`github_issue_view`) and check: every decision of the last updater brief is present,
     `## Decisions` and `## Dependencies / references` survive if the issue had them when this
     run started (Setup step 2) or a brief of this run added them (a section the issue never
     had is not missing), and every native blocker the user agreed to add shows on the
     `Blocked by:` line, and no claim is still marked "unverified". A missing blocker link → ask
     the user to add it; no `issue-approver` launch before it is there. A claim still marked
     "unverified" → settle it as step 6 says, or ask the user; no `issue-approver` launch
     before it is confirmed, fixed, or the user agrees to leave it open, with the reason
     written in the issue. Other missing items → one more `issue-updater` launch (no new
     analyst round), then view again; still missing → stop and report. Step 5's
     updater-failure rule applies to that launch.
   - Launch the **issue-approver agent** with the issue number. For cross-repo issues include `--repo owner/repo`. The agent sets the status via `mcp__mcp-workspace__github_issue_set_status` (cross-repo: `reference_name`), synchronously. An issue already further along than the approval target is not regressed — the agent reports it as not approved.
   - **After approval to `status-02` the issue leaves analysis — do not touch the body again.** `status-02` queues it for automated planning, which picks it up and moves it to `status-03`; that transition is expected, not drift. There is no safe window: if something must change later, post a comment, and if it invalidates the analysis, tell the user. A comment does not reach the plan: `create_plan` sends only the title and body. So everything planning needs must be in the body before approval. If the issue had an open native blocker, approval sets `status-01b:analysed-awaiting-blocker` instead: it waits for the blocker and is not planned. Leave its body untouched only until its re-analysis session — `/issue_analyse_supervisor`, opened once the last open blocker has closed — which may rewrite the body and then approves it to `status-02`. Never edit an approved issue for bookkeeping alone.
     - **Re-analysis at `status-01b`** — an issue that starts this run at
       `status-01b:analysed-awaiting-blocker` is a re-analysis (started by vscodeclaude for
       issues assigned to the user, or by `/epic_run`'s final round). Before round 1, read the
       `Blocked by:` line from Setup step 2 as `issue_approve` step 3 does: an open blocker →
       stop and report "still blocked by #N", no status change; unreadable blockers or a failed
       lookup → stop and report. All blockers closed → run the workflow under step 6's one-pass
       rule; step 6's loop triggers and step 7 still apply.
     - Round 1's analyst brief adds:
       - each blocker from the `Blocked by:` line, with its PRs from the `PR:` lines of that
         blocker's `github_issue_view`. No `Blocked by:` line → say there are no blockers to
         name. A closed blocker without a `PR:` line → "no PR found via the issue view", and the
         run proceeds. A cross-repo blocker that isn't a reference project → only its ref;
       - "The merged implementations may differ from what the issue assumes — check every
         interface the issue relies on (names, signatures, orders / registries, files near the
         size limit).";
       - confirm each blocker's code is on `origin/<base>` — a restarted session may only have
         fetched, so the local base can lag.
     - Approval follows `issue_approve`'s rules: `01b` → `02`, or the issue stays at `01b` with
       a new open blocker.
   - Notify the user with a short completion message: rounds run, decisions made, status transition. **This is the last line you output** — no trailing caveats, no restating open items, no speculation about what's next.

**Analysis Log Format** (each run starts with a `# Run` header; each round is appended under it):

```
# Run {n} — {date}
**Core intent**: {one sentence from the title and ## Problem}

## Round {r} — {date}
**Engineer findings**: {bulleted list of items from analysis}
**Triage**: {per finding: in scope / adjacent; autonomous / escalate, with brief reason; defaults taken}
**User decisions**: {questions asked and answers received, if any}
**Accumulated decisions**: {running list of all decisions made so far}
**Issue updated**: {yes/no — what changed in the issue}
**Updater deviations**: {the updater's "Differs from your brief": none, or each deviation; decision-changing ones are findings}
**Status**: {continuing / no new questions}
```

**Agent instructions:** The agents load `.claude/CLAUDE.md` themselves. Still restate the most load-bearing rules in the launch prompt (use `mcp__mcp-workspace__*` tools not native file tools; no `cd` prefix; approved commands only) as a safety net.

Analysis is **read-only**: engineers do not change files outside `.scratch/`. Engineers report scope gaps as findings but do not propose follow-up issues — splitting the scope is the user's call (see the triage table).

**Triage Guidelines:**

| Autonomous (decide directly) | Escalate to User |
|---|---|
| Implementation approach (which module, pattern) | Feature scope changes ("should we also handle X?") |
| Constraint identification (non-obvious gotchas) | Ambiguous requirements ("does the user mean X or Y?") |
| Feasibility assessment ("yes this is doable") | Breaking changes / API surface decisions |
| Technical debt observations (flag, don't block) | Alternatives without a KISS / existing-structure default |
| Structure and formatting of issue text | Dependency introductions |
| | Follow-up issues or splitting the scope |

**Escalation:** If you are unsure whether something is autonomous or needs user input, default to asking — except a design question with a KISS / existing-structure default that changes neither scope nor requirements (step 3). The cost of one extra question is low; the cost of a wrong assumption about scope is high.
