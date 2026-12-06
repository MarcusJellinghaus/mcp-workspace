# Step 1 — Move recommendation logic out of `branch_status.py` (no behaviour change)

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` exactly. This is a pure move: no behaviour change, no edits to existing tests. Write the new test first, then move the code, run all checks from the summary, and commit once.

## WHERE

- New: `src/mcp_workspace/checks/branch_status_recommendations.py`
- Modified: `src/mcp_workspace/checks/branch_status.py`
- New test: `tests/checks/test_branch_status_recommendations_module.py`

## WHAT

Move verbatim from `branch_status.py` to `branch_status_recommendations.py`:

```python
_LINKED_BRANCH_BLOCKS_KEY = "linked_branch_blocks"
_BLOCKING_MERGE_STATES: frozenset[str] = frozenset({"unstable", "blocked", "dirty"})

def _apply_pr_merge_override(
    rebase_needed: bool | None, rebase_reason: str, pr_mergeable: bool | None
) -> tuple[bool | None, str]: ...

def _generate_recommendations(report_data: dict[str, Any]) -> list[str]: ...
```

## HOW

- New module imports: `CIStatus`, `GITHUB_TOKEN_HINT` from `checks.branch_status_rendering`; `_merge_state_recommendation` from `checks.branch_status_unstable`; `TaskTrackerStatus` from `workflows.task_tracker`.
- `branch_status.py`:
  - `from mcp_workspace.checks.branch_status_recommendations import _LINKED_BRANCH_BLOCKS_KEY, _apply_pr_merge_override, _generate_recommendations` (same names; tests import/spy on them there).
  - Keep calling `_generate_recommendations(report_data)` through the module global (a test patches `mcp_workspace.checks.branch_status._generate_recommendations`).
  - Remove now-unused imports: `_merge_state_recommendation`, `GITHUB_TOKEN_HINT` (ruff F401). Keep `_recheck_unstable`.
  - Comment above `_LINKED_BRANCH_BLOCKS_KEY` moves with it.
- Module docstring of the new file: what it holds and that `branch_status` re-exports the names its tests use.

## ALGORITHM

None (move only).

## DATA

Unchanged.

## Tests (write first)

`tests/checks/test_branch_status_recommendations_module.py`:
- `branch_status._generate_recommendations is branch_status_recommendations._generate_recommendations` (same for `_apply_pr_merge_override`, `_LINKED_BRANCH_BLOCKS_KEY`).
- `branch_status_recommendations._generate_recommendations({"ci_status": CIStatus.PASSED, "rebase_needed": False})` returns `["Ready to merge"]` (smoke test of the moved code).

All existing tests must pass unchanged.

## Commit

`refactor(checks): move branch-status recommendations to own module`
