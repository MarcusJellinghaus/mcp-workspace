# Step 9 — Remote collector: `collect_remote_branch_status`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_9.md`. Create `checks/branch_status_remote.py`, which builds a `BranchStatusReport` for a remote target from GitHub only, reusing the helpers from steps 2, 4, 8. `branch_status` must not import this module. Tests first, then code, all checks (tach, lint-imports too), one commit.

## WHERE

- New: `src/mcp_workspace/checks/branch_status_remote.py`
- New test: `tests/checks/test_branch_status_remote.py`

## WHAT

```python
def branch_head_or_none(manager: BaseGitHubManager, branch: str) -> BranchHead | None:
    """get_branch_head, or None on any error (logged at debug)."""

def collect_remote_branch_status(
    project_dir: Path, target: BranchStatusTarget, max_log_lines: int = 300
) -> BranchStatusReport: ...
```

## HOW

- Imports from `branch_status`: `BranchStatusReport`, `create_empty_report`, `_collect_issue_context`, `_malformed_base`, `_collect_pr_section`, `_collect_github_label`, `_marked_comment_context`; `_generate_recommendations`, `_LINKED_BRANCH_BLOCKS_KEY` from `branch_status_recommendations` (not the test-compatibility re-exports in `branch_status`); `_collect_ci_status` from `branch_status_ci`; `linked_branch_blocks`, `CIStatus` from `branch_status_rendering`; managers from `github_operations`; `config` for trusted commenters; `TaskTrackerStatus`.
- Managers built once from `target.manager_kwargs(project_dir)`: `IssueManager(**kw)`, `PullRequestManager(**kw)`, `CIResultsManager(**kw)`. A construction failure falls through to the outer fallback.
- Every GitHub-backed piece absorbs its own errors (head → `None`, default branch → `None`, PR base → skipped, compare → unknown). The whole body sits in one `try`; any exception → fallback report.
- Default branch: `pr_manager.get_default_branch()` in a broad `try` (not `PullRequestManager.default_branch`, which is `""` in `repo_url` mode).
- Base branch: `_malformed_base(issue_data)` → MALFORMED label, rebase `None`, reason `base branch malformed in issue #N`. Else issue `base_branch` → PR base (`find_pull_request_by_head(branch)[0]["base_branch"]`, in `try`) → default branch → `None` (`base_branch="unknown"`, rebase `None`, reason `base branch unknown`).
- Rebase: `behind = pr_manager.get_behind_by(base, branch)` in `try`; reason as `needs_rebase`: `up-to-date`, `1 commit behind`, `N commits behind`; exception → `(None, f"Error comparing with {base} on GitHub: {e}")`. Then `_collect_pr_section` applies `_apply_pr_merge_override` as in local mode.
- CI: `_collect_ci_status(project_dir, branch, max_log_lines, ci_manager=ci_mgr, head_sha=lambda: head.sha if head else None)`.
- Marked comment: `_marked_comment_context(project_dir, comment, head_info=lambda: (head.sha[:7], head.committed_at) if head and head.committed_at else None)`.
- Tasks: `TaskTrackerStatus.NOT_CHECKED`, reason `"remote target"`, not blocking.
- Linked branch: `target.linked_branch_fields()`.
- `report_data` as in `collect_branch_status`, plus `"remote": True`; `is_default_branch = branch == default`.
- Report: `remote=True`, `target_label=target.label`, `branch_name=target.branch`.
- Fallback: `replace(create_empty_report(ci_status=CIStatus.UNKNOWN), branch_name=target.branch, remote=True, target_label=target.label, tasks_status=TaskTrackerStatus.NOT_CHECKED, tasks_reason="remote target")`.

## ALGORITHM

```
issue_mgr, pr_mgr, ci_mgr = managers(target); head = branch_head_or_none(pr_mgr, branch)
issue_data, comment = _collect_issue_context(issue_mgr, N, trusted); default = default_branch_or_none(pr_mgr)
base, base_result, err_issue, rebase = base/rebase as above (compare behind_by)
ci = _collect_ci_status(..., ci_manager=ci_mgr, head_sha=...); pr = _collect_pr_section(pr_mgr, branch, ci, rebase…, trusted)
recs = _generate_recommendations({... , "remote": True})
return BranchStatusReport(..., remote=True, target_label=target.label)
```

## DATA

`BranchStatusReport` with `remote=True`, `tasks_status=NOT_CHECKED`.

## Tests (write first)

`tests/checks/test_branch_status_remote.py` (patch the managers in `branch_status_remote`; no git calls must happen — patch `mcp_workspace.checks.branch_status.get_head_commit_info` and `needs_rebase` to raise):
- Managers built with `repo_url` for a reference target and with `project_dir` for a workspace target.
- Base from issue section; from PR base; from `get_default_branch()`; nothing → `unknown`, `rebase_needed is None`, no clean recommendation.
- Malformed Base Branch section → `MALFORMED (issue #N: …)`, rebase not checked, recommendation to fix it.
- `get_behind_by` 0 / 1 / 3 → `up-to-date` / `1 commit behind` / `3 commits behind`; raises → `rebase_needed is None`; behind + PR mergeable → overridden.
- CI: run sha == head → `PASSED`; `get_branch_head` raises → `CI=UNKNOWN`.
- Marked comment older than head committer date → stale; header uses `branch head`.
- Clean case → `GitHub checks clean — task tracker not checked`, never `Ready to merge`; `Tasks=NOT_CHECKED (remote target)` and `Target:` line in `format_for_llm()`.
- Linked-branch row from `target.linked_branch_fields()` (`LINKED_VIA_PR` when `closing_pr` set).
- Manager construction raises → fallback report: branch name kept, `remote=True`, `Target:` line, `NOT_CHECKED`, `CI=UNKNOWN`.

## Commit

`feat(checks): remote branch status collected from GitHub`
