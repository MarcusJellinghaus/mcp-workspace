# Step 4 — Docs and the `issue_update` skill

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_4.md`)
for issue #440. Steps 1–3 are done (`github_issue_view` now renders `PR:` and
`Closed` lines). Documentation and skill text only — no code. Follow the Writing
style section of `.claude/CLAUDE.md` (short, no filler). Use the MCP tools. Run
pylint, pytest (`-n auto`) and mypy to confirm nothing broke. Run
`run_format_code`, then commit only the files of this step with one commit.

## WHERE

- `README.md` — "Commenter trust" section (around line 132) and the tools
  table row for `github_issue_view` (around line 358)
- `SECURITY.md` — trust-marker bullet for `github_issue_view` (around line 61)
- `docs/release-notes.md` — new section at the top
- `.claude/skills/issue_update/SKILL.md` (this repo's copy only)

## WHAT

1. **README "Commenter trust"**: add a bullet:
   - Issue PRs: `github_issue_view` lists the issue's PRs; lines by untrusted
     authors are prefixed `PR: [untrusted @login]`. A PR in another repository is
     trusted only through `trusted_commenters` (its role is relative to that
     repository).
2. **README tools table**, `github_issue_view` row: "Shows a GitHub issue with its
   comments, its PRs and how it was closed; `body_file` saves the raw body for
   read-modify-write".
3. **README** (same section as the tools table or below the trust bullets, one
   short note): only PRs linked by `Closes #N` or by hand are listed; older
   GitHub Enterprise Server versions whose GraphQL schema lacks these fields get
   `PR: unknown (lookup failed)`.
4. **SECURITY.md**: extend the `github_issue_view` bullet — PR lines by untrusted
   authors carry `[untrusted @login]`; PR lines contain no free text.
5. **docs/release-notes.md**, new top section
   `## Next minor release — github_issue_view shows the issue's PRs (#440)`:
   - new always-on lines after the header (`PR: #N open|open (draft)|merged|closed → <base>`,
     `owner/repo#N` for other repos, `Closed: …` forms), one extra GraphQL request;
   - `PR: unknown (lookup failed)` on failure (incl. older GHES);
   - trust rule for other repos' PRs;
   - tools that parse the rendered view must ignore the new header lines; use
     `body_file` for the body.
6. **issue_update SKILL.md**:
   - Step 2 (Fetch): call `github_issue_view` with the issue number,
     `include_comments=false`, a large `max_lines` and
     `body_file=".scratch/issue-<number>.md"`. The rendered view is kept only for
     the stop checks (output starts with `# #<number>: `, no `... truncated:
     showing`, summary line not listing `title/body`). The header description
     lists the `PR:` / `Closed` lines among the lines to ignore.
   - The current body is the file, not the rendered view.
   - Step 4 (Write): edit the file with `edit_file` / `save_file` and call
     `github_issue_edit(number=…, title=…, body_file=".scratch/issue-<number>.md")`.
   - Step 5 (Temp files) deletes `.scratch/issue-<number>.md`;
     `mcp__mcp-workspace__delete_this_file` is already in `allowed-tools`.
   - Remove the "Write back the body only, never header lines" /
     `(no description)` wording that no longer applies (the file holds the raw
     body; an empty body is a 0-byte file).

## HOW / ALGORITHM / DATA

Not applicable — text only. Keep each change to the lines above; do not touch
other skills or other repos' copies of `issue_update`.
