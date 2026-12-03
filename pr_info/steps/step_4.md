# Step 4 — Documentation of the new tools

## LLM prompt

> Read `pr_info/steps/summary.md` and the tool docstrings in
> `src/mcp_workspace/toolset/github_dependencies.py`, then implement `pr_info/steps/step_4.md`.
> Docs only; no code or test change. Run pylint and pytest (`-n auto`) to confirm nothing broke.
> Produce one commit.

## WHERE / WHAT

| File | Change |
|---|---|
| `README.md` | Tool table: two rows next to `github_subissue_*`, e.g. `github_issue_blocked_by_add` — "Marks an issue as blocked by another (same repo, workspace or reference project); to mark A as blocking B, call it with (B, A)" — "Mark issue 43 as blocked by 42"; and `github_issue_blocked_by_remove`. |
| `docs/LIBRARY_USE.md` | Add both names to the `workspace.github` row with read-only `no` (line ~51). |
| `.claude/CLAUDE.md` | Tool mapping: `Add a "blocked by" link` → `mcp__mcp-workspace__github_issue_blocked_by_add`, `Remove a "blocked by" link` → `mcp__mcp-workspace__github_issue_blocked_by_remove`, after the sub-issue rows. |
| `SECURITY.md` | "GitHub tools" list: one bullet — the `blocker` of `github_issue_blocked_by_add` / `_remove` must be in the workspace repo or a reference project's repo, on the same GitHub host; anything else is rejected before any request. |
| `tests/LLM_Test.md` | After the sub-issue steps (~line 248), a numbered block: create two throwaway issues; `github_issue_blocked_by_add(number=<B>, blocker=<A>)` → `Marked #B as blocked by #A — <url of B> (open blockers: 1, may lag)`; again → `already blocked by #A` error; `github_issue_view(<B>)` shows `Blocked by:` with `#A`; `github_issue_blocked_by_remove(number=<B>, blocker="#<A>")` → `Removed blocker #A from #B — ...`; again → `not blocked by #A` error; `blocker=<B>` on B → self-link error; a `/pull/` URL → invalid-blocker error; close both issues. |

## HOW

- Follow the surrounding style and column format of each file. Keep each addition to one line or row
  where the file uses tables.
- `.claude/CLAUDE.md` isn't a protected file (only `.mcp*.json`, `.claude/settings*.json` and
  `.mcp-file-access` are), so edit it with `edit_file`.

## Checks

`run_pytest_check(extra_args=["-n", "auto"])`. Then `run_format_code` and commit.
