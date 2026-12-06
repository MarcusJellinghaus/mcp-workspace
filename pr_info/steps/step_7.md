# Step 7 — Local mode with a target: `collect_branch_status(..., *, target=None)`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_7.md`. Add the keyword-only `target` parameter to `collect_branch_status`. `target=None` must keep today's path exactly. Tests first, then code, all checks, one commit.

## WHERE

- `src/mcp_workspace/checks/branch_status.py`
- New test: `tests/checks/test_branch_status_local_target.py`

## WHAT

```python
def collect_branch_status(
    project_dir: Path,
    max_log_lines: int = 300,
    *,
    target: "BranchStatusTarget | None" = None,
) -> BranchStatusReport:
```

## HOW

- `from mcp_workspace.checks.branch_status_target import BranchStatusTarget` under `TYPE_CHECKING` only.
- Issue number: `target.issue_number if target is not None else extract_issue_number_from_branch(branch_name)` (the `extract_issue_number_from_branch` call stays in the `None` path, through the module name).
- Linked branch: `target.linked_branch_fields() if target is not None else _collect_linked_branch_status(project_dir, branch_name)`.
- Everything else unchanged (local CI, rebase, task tracker, marked comment against local HEAD). `remote` stays `False`; no `target_label`.
- Docstring: `target` — a resolved local target (its branch is the checked-out branch); supplies the issue number and the linked-branch state.

## ALGORITHM

```
branch = get_current_branch_name(project_dir)          # unchanged
number = target.issue_number if target else extract_issue_number_from_branch(branch)
issue_data, comment = _collect_issue_context(issue_manager, number, trusted) if number is not None
linked = target.linked_branch_fields() if target else _collect_linked_branch_status(project_dir, branch)
... unchanged ...
```

## DATA

Unchanged report shape.

## Tests (write first)

`tests/checks/test_branch_status_local_target.py` (patch the same `branch_status` names the existing tests patch):
- Branch `456-foo`, target issue 123 → `IssueManager().get_issue` called with 123; `extract_issue_number_from_branch` not called; `_collect_linked_branch_status` not called.
- Target with `closing_pr` → report `linked_branch_status == LINKED_VIA_PR`, `closing_pr_candidate` set, `linked_branch_issue_number == 123`; without → `OK`, `linked_branches == (branch,)`.
- Report has `remote is False`; `format_for_llm()` has no `Target:` line.
- `target=None` still calls `_collect_linked_branch_status(project_dir, branch)` (one regression test).

## Precondition

If `checks/branch_status.py` exceeds 750 lines after this step, write one line to `pr_info/.blocked.txt` and stop.

## Commit

`feat(checks): local branch status for a resolved issue target`
