---
description: Update GitHub issue with refined content from analysis discussion
disable-model-invocation: true
argument-hint: "<issue-number> [--repo owner/repo]"
allowed-tools:
  - mcp__mcp-workspace__github_issue_view
  - mcp__mcp-workspace__github_issue_edit
  - mcp__mcp-workspace__git
  - mcp__mcp-workspace__get_reference_projects
  - mcp__mcp-workspace__save_file
  - mcp__mcp-workspace__edit_file
  - mcp__mcp-workspace__delete_this_file
  - mcp__mcp-workspace__read_file
  - mcp__mcp-workspace__list_directory
  - mcp__mcp-workspace__search_files
---

# Update GitHub Issue

Based on our prior `/issue_analyse` discussion, update the GitHub issue with refined content.

**Cross-repo:** `--repo owner/repo` (argument or launch prompt) resolves as in the
"Cross-Repo Issues" section of `.claude/skills/issue_approve/SKILL.md`. For another repo's
issue, pass `reference_name` on `github_issue_view` and `github_issue_edit`.

**Instructions:**
1. If no issue context is found from prior analysis, respond: "No issue context found. Please run `/issue_analyse <number>` first."

2. **Fetch** the current issue: `mcp__mcp-workspace__github_issue_view` with the issue
   number, `include_comments=false`, a large `max_lines` (e.g. 5000) and
   `body_file=".scratch/issue_body_<key>.md"`, where `<key>` is `<N>`, or
   `<owner>_<repo>_<N>` for another repo's issue.
   - **The current body is that file**, not the rendered view. The view is used only
     for the stop checks below.
   - **Header:** a title line, a `State:` line, and optionally a
     `Contains text from untrusted authors:` line, a `Linked branches:` line, `PR:` lines
     and a `Closed` line. Ignore them.
   - **Stop without writing** and report the reason if:
     - the output does not start with `# #<number>: ` — any other output is a failure,
       including `GitHub rate limit …` / `GitHub request failed …`;
     - the last line of the output starts with `... truncated: showing`;
     - the `Contains text from untrusted authors:` header line lists `title/body`.

     Marker or fence text quoted *inside* the body is not a signal.

3. Draft updated issue text with:
   - Clear, concise title
   - Well-structured body with implementation ideas

4. **Write:** edit `.scratch/issue_body_<key>.md` with `edit_file` / `save_file`, then call
   `mcp__mcp-workspace__github_issue_edit(number=…, title=…, body_file=".scratch/issue_body_<key>.md")`.
   The result must start with `Updated issue #`; anything else → report failure.

5. **Temp files:** afterwards, delete only the files this run wrote to `.scratch/`, with
   `mcp__mcp-workspace__delete_this_file`; never delete `.scratch/` itself.

**Editing Base Branch:**
- To add a base branch: Insert `### Base Branch` section with the branch name
- To change a base branch: Update the content under the existing section
- To remove a base branch: Delete the entire `### Base Branch` section

The base branch must be a single line and a valid git ref name (no spaces, `..`, `~^:?*[\`, `@{` or `//`; no leading `-`/`.`; no trailing `.`, `/` or `.lock`). `github_issue_edit` rejects an invalid value on write; if it is written another way, it is ignored and the base branch falls back — see `docs/repository-setup/github.md` in the mcp-coder repository.

**The updated issue should include:**
- Summary of the requirement
- Discussed implementation approach (concise)
- `## Constraints & Rationale` — non-obvious gotchas and the "why" behind decisions. Skip if none identified.
- `## Decisions` table — decided topics so `/issue_analyse` won't re-ask. Skip if none yet.
- **`## Dependencies / references`** — preserve the links to the epic, design doc, dependencies, and curated siblings when rewriting; add the section if missing and the issue isn't standalone.
