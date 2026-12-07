# Summary — Public linked-branch check with an explicit issue number (#457)

## Goal

Make the linked-branch check of `check_branch_status` reusable by mcp_coder (consumer: MarcusJellinghaus/mcp_coder#1612). Today the logic is private (`_collect_linked_branch_status` in `checks/branch_status.py`), derives the issue number from the branch name, builds its own manager, and drops the closing-PR data whenever linked branches exist. mcp_coder needs that data to map the result to its own `bool | None` verdicts.

No behaviour change in either repo: `check_branch_status` output, merge verdicts and the private function's 4-tuple stay exactly as they are.

## Architectural / design changes

- **New public module `mcp_workspace.checks.linked_branch`** with:
  - `LinkedBranchCheck` — frozen dataclass:
    ```python
    LinkedBranchCheck(
        state: LinkedBranchStatus,
        linked_branches: tuple[str, ...],
        closing_prs: tuple[ClosingPRRef, ...],
        matching_closing_pr: ClosingPRRef | None,   # first closing PR (GraphQL order) headed by branch_name
        closing_pr_candidate: ClosingPRRef | None,  # as today; separate from matching_closing_pr
    )
    ```
    Field names are binding (mcp_coder#1612 uses them).
  - `check_linked_branch(manager: IssueBranchManager, issue_number: int, branch_name: str) -> LinkedBranchCheck`. The caller passes the manager and the issue number. The function always evaluates both linked branches and closing PRs and never raises: a failed or raising lookup → `UNKNOWN` with empty tuples and `None` PR fields. It never returns `NOT_CHECKED`.
  - Module constant `_UNKNOWN` — the single shared `UNKNOWN` result (safe: frozen).
- **`_collect_linked_branch_status` becomes a thin wrapper**: extracts the issue number from the branch name (`NOT_CHECKED` without one), builds `IssueBranchManager` in `branch_status` (construction error → `UNKNOWN`), calls `check_linked_branch`, projects to `(state, linked_branches, issue_number, closing_pr_candidate)`.
- **Single home for the state rules**: the decision logic and its explanation (linked branch beats closing PR; when a candidate is set) live only in `check_linked_branch`.
- **Data source unchanged**: `IssueBranchManager.get_linked_branch_and_closing_prs_or_none` (name-only, swallows errors to `None`). The function has the no-argument path's semantics, not the repository-aware `issue=N` path (`BranchStatusTarget.linked_branch_fields()`); they may differ for the same issue, by design.
- **Layering**: `checks` → `github_operations` is already allowed (tach, `.importlinter`); no config change. `linked_branch.py` imports `LinkedBranchStatus` from `checks/branch_status_rendering.py`, never from `branch_status` (cycle).
- **Not changed**: `checks/__init__.py` (stays export-free; consumers import from the module), `ClosingPRRef`, `LinkedBranchStatus`, `get_linked_branch_and_closing_prs_or_none` signatures.

## Verdict mapping for the consumer

mcp_coder's verdict = `None` if `state is UNKNOWN`, else `True` if `branch_name in linked_branches or matching_closing_pr is not None`, else `False`.

## Files

| Action | Path |
|--------|------|
| Create | `src/mcp_workspace/checks/linked_branch.py` |
| Create | `tests/checks/test_linked_branch.py` |
| Modify | `src/mcp_workspace/checks/branch_status.py` (wrapper) |
| Modify | `src/mcp_workspace/github_operations/issues/linked_branches_mixin.py` (comment above `_LINKED_BRANCH_AND_CLOSING_PRS_QUERY`) |
| Modify | `docs/release-notes.md` (new top section) |

Existing tests (`tests/checks/test_branch_status*.py`) are **not** modified.

## Steps

1. `step_1.md` — public `check_linked_branch` + `LinkedBranchCheck`, its tests, release-notes entry.
2. `step_2.md` — `_collect_linked_branch_status` becomes a thin wrapper over it; update the stale query comment.
