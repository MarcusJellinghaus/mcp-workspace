# Step 2 — `_collect_linked_branch_status` becomes a thin wrapper

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md` exactly. Refactor `_collect_linked_branch_status` in `src/mcp_workspace/checks/branch_status.py` to delegate to `check_linked_branch` (added in step 1) and update the stale comment in `linked_branches_mixin.py`. Do **not** modify any existing test — they are the regression guard for this step. Run `run_format_code`, pylint, mypy, pytest (`-n auto`), tach, lint-imports and vulture; all must pass. Produce exactly one commit.

## Preconditions

- If `src/mcp_workspace/checks/linked_branch.py` does not define `check_linked_branch` and `LinkedBranchCheck`, write one line to `pr_info/.blocked.txt` and stop.
- If any existing test in `tests/checks/` fails after the refactor and would pass only by editing that test, write one line to `pr_info/.blocked.txt` and stop.

## WHERE

- Modify `src/mcp_workspace/checks/branch_status.py` — `_collect_linked_branch_status` and imports
- Modify `src/mcp_workspace/github_operations/issues/linked_branches_mixin.py` — comment above `_LINKED_BRANCH_AND_CLOSING_PRS_QUERY` (lines 65–67)

## WHAT

Signature unchanged:

```python
def _collect_linked_branch_status(
    project_dir: Path, branch_name: str
) -> tuple[LinkedBranchStatus, tuple[str, ...], int | None, ClosingPRRef | None]:
```

Shorter docstring: derives the issue number from the branch name (returned so the renderer never re-derives it); no number → `NOT_CHECKED`, no request; manager construction failure (e.g. no token raises `ValueError`) → `UNKNOWN`, since the outer handler of `collect_branch_status` would otherwise discard the whole report; state rules: see `check_linked_branch`. Returns `(state, linked branch names, issue number, closing PR candidate)`; issue number is `None` only for `NOT_CHECKED`.

## HOW

- Add `from mcp_workspace.checks.linked_branch import check_linked_branch`.
- Keep `IssueBranchManager` imported and **constructed in `branch_status`** (tests patch `mcp_workspace.checks.branch_status.IssueBranchManager`).
- Keep the call site in `collect_branch_status` unchanged: `_collect_linked_branch_status(project_dir, branch_name)` (positional; asserted by `tests/checks/test_branch_status_local_target.py`).
- `ClosingPRRef` import stays (used by `BranchStatusReport` and the return type).
- The `try` wraps only the construction; lookup errors are handled inside `check_linked_branch`.

## ALGORITHM

```
issue_number = extract_issue_number_from_branch(branch_name)
if issue_number is None: return (NOT_CHECKED, (), None, None)
try: manager = IssueBranchManager(project_dir=project_dir)
except Exception: logger.debug("Linked branch lookup failed", exc_info=True); return (UNKNOWN, (), issue_number, None)  # pylint: disable=broad-exception-caught
check = check_linked_branch(manager, issue_number, branch_name)
return (check.state, check.linked_branches, issue_number, check.closing_pr_candidate)
```

## DATA

Exactly today's 4-tuple; `TestCollectLinkedBranchStatus` in `tests/checks/test_branch_status_linked_branch.py` and every test that patches `branch_status._collect_linked_branch_status` pass unchanged.

## Comment update — `linked_branches_mixin.py`

Replace

```python
# Combined query returning both linked branches and open closing PRs for an
# issue, so _collect_linked_branch_status can resolve its fallback state in
# one request.
```

with

```python
# Combined query returning both linked branches and open closing PRs for an
# issue, so checks.linked_branch.check_linked_branch can resolve its fallback
# state in one request.
```

## Tests

No new tests: the existing `TestCollectLinkedBranchStatus` matrix (incl. `test_manager_init_failure_is_unknown`, `test_lookup_exception_is_unknown`, `test_non_issue_branch_is_not_checked_and_makes_no_request`) pins the wrapper's behaviour.

## Final check

`checks/branch_status.py` ≤ 750 lines (`check_file_size(max_lines=750)`); it shrinks with this step.

## Commit message

`refactor(checks): delegate linked-branch status to check_linked_branch (#457)`
