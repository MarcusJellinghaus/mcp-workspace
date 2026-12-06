# Step 12 — Docs: usage text, README, release notes

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_12.md`. Update the `get_reference_projects` usage text and its pinned tests, the README (14 added lines or fewer in total) and the release notes. Update the pinned tests first, then the text, all checks, one commit.

## WHERE

- `src/mcp_workspace/toolset/reference.py` (usage string in `get_reference_projects`)
- `tests/test_reference_projects_mcp_tools.py`, `tests/test_reference_reads_at_ref.py` (pinned usage text)
- `README.md`
- `docs/release-notes.md`

## WHAT

New usage text:

```
"Pass a name as reference_name to the reference file tools, git(), the GitHub "
"read tools and check_branch_status (with issue); issues can also be created, "
"edited and commented on"
```

README (`README.md`):
- Tools table (after `check_file_size`, line ~381): one row
  `| check_branch_status | Reports CI, PR, rebase, task tracker and issue status of the current branch; with issue (and reference_name) checks that issue's branch from GitHub, also when not checked out | "Is issue 42's branch ready to merge?" |`
- Line 58 cross-repo list: add "and `check_branch_status` (with `issue`)" to the tools that accept `reference_name`.
- Line ~545: replace the quoted usage text with the new one.

Release notes (`docs/release-notes.md`), new section at the top:

```
## Next minor release — check_branch_status issue target (#456)

- `check_branch_status(issue=N)` checks issue N's branch, taken from GitHub: its single linked branch, else the single open PR that closes it (target repository only). Ambiguous or unresolvable → `Error: …` listing the candidates and why each was ignored.
- Checked-out branch → full local checks with N as the issue. Any other branch, or `reference_name=R` → remote mode from GitHub only: `Target:` first line, `Tasks=NOT_CHECKED`, never `Ready to merge` (`GitHub checks clean — task tracker not checked`); rebase status from GitHub compare.
- `issue` needs a GitHub token. No arguments → unchanged output.
- Python API: `collect_branch_status(..., *, target=None)`, `BranchStatusReport.remote` / `target_label`, `TaskTrackerStatus.NOT_CHECKED`.
```

## HOW

- Pinned tests: replace the old usage string literal with the new one (lines ~72, ~114 in `test_reference_projects_mcp_tools.py`, ~387 in `test_reference_reads_at_ref.py`).
- Count README line delta with `git diff --stat README.md` (via the MCP `git` tool) and `check_file_size`.

## ALGORITHM

None.

## DATA

None.

## Tests

The updated pinned usage-text tests (write first, see them fail, then change `reference.py`).

## Precondition

If the README additions exceed 14 lines or `README.md` exceeds 750 lines, write one line to `pr_info/.blocked.txt` and stop. Do not add `README.md` to `.large-files-allowlist`.

## Commit

`docs: check_branch_status issue / reference_name target`
