# Step 3 — Report fields, `NOT_CHECKED` and remote rendering

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_3.md`. Add the remote-mode report fields, `TaskTrackerStatus.NOT_CHECKED`, the remote-only rendering and the remote clean recommendation. Default (non-remote) output must not change. Tests first, then code, all checks, one commit.

## WHERE

- `src/mcp_workspace/workflows/task_tracker.py`
- `src/mcp_workspace/checks/branch_status.py` (dataclass fields only)
- `src/mcp_workspace/checks/branch_status_rendering.py`
- `src/mcp_workspace/checks/branch_status_recommendations.py`
- New test: `tests/checks/test_branch_status_remote_rendering.py`

## WHAT

```python
class TaskTrackerStatus(StrEnum):
    ...
    NOT_CHECKED = "NOT_CHECKED"   # remote target: pr_info/ not readable

@dataclass(frozen=True)
class BranchStatusReport:
    ...  # existing fields unchanged, append at the end:
    remote: bool = False
    target_label: str | None = None   # "owner/repo#N"
```

Update the `TaskTrackerStatus` docstring to list `NOT_CHECKED`.

## HOW

`branch_status_rendering.py`:
- `format_report_for_llm`: when `report.remote`, insert as **first** line
  `f"Target: {report.target_label or 'unknown'} → {report.branch_name} (remote — not checked out)"`.
- `_format_linked_branch_line`, `LINKED_VIA_PR` text: `"PR branch matches current branch '…'"` → `"PR branch matches branch '…'"` when `report.remote` (word chosen as `"branch" if report.remote else "current branch"`). Other states unchanged.
- `_format_last_marked_comment_lines`: prefix `"branch head"` instead of `"HEAD"` when `report.remote` (both the known and the `unknown` form).
- `format_report_for_human`: add `TaskTrackerStatus.NOT_CHECKED: "⏭️"` to `tasks_icon_map`. No `Target:` line.

`branch_status_recommendations.py::_generate_recommendations`:
- `remote = report_data.get("remote", False)`.
- In the clean block: `if remote: append("GitHub checks clean — task tracker not checked")` else the existing `Ready to merge` variants.

`Tasks=NOT_CHECKED (remote target)` needs no rendering code: the remote collector (step 9) sets `tasks_reason="remote target"`.

## ALGORITHM

```
lines = [] ; if report.remote: lines.append(target_line)
lines += [branch line, status summary, ...]   # unchanged
```

## DATA

Two new defaulted report fields; one new enum member.

## Tests (write first)

`tests/checks/test_branch_status_remote_rendering.py` (build `BranchStatusReport` directly):
- remote report: first LLM line is `Target: o/r#5 → 5-x (remote — not checked out)`; summary contains `Tasks=NOT_CHECKED (remote target)`.
- non-remote report: no `Target:` line anywhere (also with `target_label` set).
- `format_for_human` of a remote report: no `Target:` line; task line contains `⏭️ NOT_CHECKED`.
- `LINKED_VIA_PR` remote → contains `matches branch '5-x'`, not `current branch`; non-remote unchanged.
- marked comment remote → `branch head abc1234 committed …`; unknown → `branch head unknown`.
- `_generate_recommendations` with all gates clean and `remote=True` → `["GitHub checks clean — task tracker not checked"]`, also with `pr_mergeable=True`; with `rebase_needed=None` → no clean recommendation; with `rebase_needed=True`, tasks `NOT_CHECKED`, `tasks_is_blocking=False` → contains `Rebase onto origin/<base>`.

## Precondition

If `checks/branch_status.py` exceeds 750 lines after this step, write one line to `pr_info/.blocked.txt` and stop.

## Commit

`feat(checks): remote-target report fields and rendering`
