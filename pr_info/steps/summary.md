# Summary — #458 Base-branch detection entry point that builds its own managers

## Goal

Add `detect_base_branch` / `detect_base_branch_with_source` to `github_operations`. They take
`(project_dir, current_branch=None, issue_data=None)`, build the GitHub managers themselves and
call the unchanged low-level functions in `git_operations/base_branch.py`. This moves mcp_coder's
wrapper (`workflow_utils/base_branch.py`, `_build_managers`) into mcp-workspace, so mcp_coder
(MarcusJellinghaus/mcp_coder#1613) can switch to it without behaviour change.

## Architectural / design changes

- **New thin layer above the low-level detector.** `github_operations.base_branch` only:
  1. resolves the current branch (detached HEAD → `None`, no manager built),
  2. builds `PullRequestManager(project_dir)` and, when needed, `IssueManager(project_dir=project_dir)`,
     each in its own `try` (failure → `None`, logged at debug),
  3. delegates to `git_operations.base_branch.detect_base_branch_with_source`.
  Detection order, malformed-section skip and the origin probe stay in `git_operations`
  (issue Base Branch → PR base → merge-base → default branch).
- **Layering unchanged.** `github_operations` already sits above `git_operations` in
  `.importlinter` and lists it in `tach.toml` `depends_on`. No config change.
- **Same names in two packages.** The low-level function is imported under the private alias
  `_low_level_detect_with_source` — no shadowing, no recursion. Docstrings state that this package
  builds the managers and the `git_operations` one does not.
- **Malformed `### Base Branch` section falls back** (PR → merge-base → default) on both paths:
  fetched issues are skipped by the low-level `_fetch_issue_data`; caller-supplied `issue_data`
  relies on every producer setting `base_branch=None` when `base_branch_error` is set (stated in
  the docstrings).
- **Public API:** both functions exported from `mcp_workspace.github_operations`.
  `BaseBranchSource` is **not** re-exported (callers import it from `git_operations`).
- **Not changed:** `git_operations/base_branch.py`, `toolset/_github_common.py`
  (`resolve_base_branch` keeps erroring on a malformed section), `checks/branch_status.py`.

## Files

| Action | Path |
|--------|------|
| Create | `src/mcp_workspace/github_operations/base_branch.py` |
| Modify | `src/mcp_workspace/github_operations/__init__.py` (import + `__all__`) |
| Create | `tests/github_operations/test_base_branch.py` |
| Modify | `tests/github_operations/test_package_exports.py` |
| Modify | `docs/release-notes.md` (new top entry) |

No new folders. No config changes (`tach.toml`, `.importlinter` untouched).

## Steps

- [Step 1](./step_1.md) — new module, export, tests, release note (one commit).
