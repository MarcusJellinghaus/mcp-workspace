# Summary — #456 check_branch_status: optional `issue` / `reference_name` target

## Goal

`check_branch_status` gains two optional parameters:

```python
issue: int | None = None            # issue whose branch to check
reference_name: str | None = None   # reference project; requires issue
```

- No arguments → unchanged behaviour and output.
- `issue=N` → the branch is resolved on GitHub (never from a branch name):
  - resolved branch == checked-out branch (workspace repo only) → **local mode**: today's full checks, with N as the issue and the linked-branch row taken from the resolution.
  - any other branch, or `reference_name` set → **remote mode**: everything comes from GitHub; task tracker `NOT_CHECKED`; never `Ready to merge`.

The issue text (#456) is the authoritative spec; this plan implements it. Read it with `github_issue_view(456)` when a detail is unclear.

## Architectural / design changes

### Layering (unchanged rules)

`toolset → checks → github_operations → git_operations`. `checks` never imports `toolset` or `github` (PyGithub). GitHub/git imports in `toolset/checks.py` stay lazy (inside the tool body); module-level type references only under `TYPE_CHECKING`.

### Data flow with `issue`

```
toolset/checks.py::check_branch_status
  validate → token → reference_repo_url → current branch (workspace only, lazy git import)
  → resolve_branch_status_target(...)            [checks/branch_status_target.py, via asyncio.to_thread]
        IssueBranchManager.get_issue_branch_candidates(N)   [github_operations, raising]
        select_branch(N, candidates)  (pure rule)
  → async_poll_branch_status(..., target=target)  [checks/branch_status_polling.py]
        target.remote → wait helpers with target-repo managers → collect_remote_branch_status
                                                   [checks/branch_status_remote.py]
        else          → today's path → collect_branch_status(..., target=target)
```

### Key design decisions (KISS)

1. **Shared helpers instead of a copy.** `collect_branch_status` is split into small helpers in `branch_status.py` (`_collect_issue_context`, `_malformed_base`, `_collect_pr_section`) that the remote collector reuses. `_marked_comment_context` gets an optional `head_info` callable. Tests keep patching the same `branch_status` names.
2. **Recommendation logic moves** to `checks/branch_status_recommendations.py` (file-size headroom). `branch_status` re-imports `_generate_recommendations`, `_apply_pr_merge_override`, `_LINKED_BRANCH_BLOCKS_KEY` under the same names and calls `_generate_recommendations` through its module global.
3. **Pure resolver.** The manager method only fetches and parses (`IssueBranchCandidates`). `select_branch()` applies the strict rule (linked branch → single OPEN closing PR, both in the target repo, compared by GraphQL node id) and is tested without mocks.
4. **Small target type.** `BranchStatusTarget(branch, issue_number, repo_url, remote, label, closing_pr)`. `repo_url=None` means the workspace repo (managers built from `project_dir`). The linked-branch state is derived by `target.linked_branch_fields()`: `closing_pr` set → `LINKED_VIA_PR`, else `OK`.
5. **One error type, formatted in `checks`.** `TargetResolutionError(message)` carries the reason and the ignored/ambiguous candidate list in its message. The resolver converts rate limits to `GitHubRateLimitError` and other lookup failures to `TargetResolutionError("could not resolve issue #N: …")`. The tool body renders all of them with `api_error(exc, reference_name)` (adds the reference-project suffix and the rate-limit text). Reference-project lookup errors (`reference_repo_url` `ValueError`) are rendered as `f"Error: {exc}"`, exactly like the GitHub tools (the message already names the project).
6. **GitHub helpers on `BaseGitHubManager`** next to `get_default_branch()`: `get_branch_head(branch) -> BranchHead(sha, committed_at)` and `get_behind_by(base, branch) -> int`. They raise; collectors absorb errors.
7. **CI staleness in remote mode.** `_collect_ci_status`, `_wait_for_ci`, `_wait_for_pr` get trailing keyword-only `ci_manager=` / `pr_manager=` / `head_sha=` (callable) parameters, passed only when set. `_is_stale_ci_run` is unchanged; callers compare `run.commit_sha` with `head_sha()` themselves. Unreadable head → `CIStatus.UNKNOWN` (collect) / poll error (wait).
8. **Rendering keyed on `report.remote`.** New report fields `remote: bool = False`, `target_label: str | None = None`. Remote only: `Target:` first line in `format_for_llm`, "branch"/"branch head" wording, `tasks_reason="remote target"` → `Tasks=NOT_CHECKED (remote target)`, clean recommendation `GitHub checks clean — task tracker not checked`. `format_for_human` gets the ⏭️ icon for `NOT_CHECKED`, no `Target:` line.

### Compatibility (mcp_coder)

New parameters keyword-only and optional; new report fields defaulted; `ClosingPRRef`, `get_linked_branch_and_closing_prs_or_none`, `create_empty_report`, `GITHUB_TOKEN_HINT` unchanged. `TaskTrackerStatus.NOT_CHECKED` lives in `workflows/task_tracker.py`.

## Files

### Created

| File | Purpose |
|------|---------|
| `src/mcp_workspace/checks/branch_status_recommendations.py` | `_generate_recommendations`, `_apply_pr_merge_override`, `_BLOCKING_MERGE_STATES`, `_LINKED_BRANCH_BLOCKS_KEY` (step 1) |
| `src/mcp_workspace/github_operations/issues/issue_branch_candidates.py` | candidate types, GraphQL query, pure parser (step 5) |
| `src/mcp_workspace/checks/branch_status_target.py` | `BranchStatusTarget`, `TargetResolutionError`, `select_branch`, `resolve_branch_status_target` (step 6) |
| `src/mcp_workspace/checks/branch_status_remote.py` | `branch_head_or_none`, `collect_remote_branch_status` (step 9) |
| `tests/checks/test_branch_status_recommendations_module.py` | step 1 |
| `tests/checks/test_branch_status_shared_helpers.py` | step 2 |
| `tests/checks/test_branch_status_remote_rendering.py` | step 3 |
| `tests/github_operations/test_base_manager_branch_head.py` | step 4 |
| `tests/github_operations/issues/test_issue_branch_candidates.py` | step 5 |
| `tests/checks/test_branch_status_target.py` | step 6 |
| `tests/checks/test_branch_status_local_target.py` | step 7 |
| `tests/checks/test_branch_status_ci_remote_head.py` | step 8 |
| `tests/checks/test_branch_status_remote.py` | step 9 |
| `tests/checks/test_branch_status_polling_remote.py` | step 10 |
| `tests/toolset/test_check_branch_status_target.py` | step 11 |

### Modified

| File | Change |
|------|--------|
| `src/mcp_workspace/checks/branch_status.py` | steps 1, 2, 3 (report fields), 7 (`target=`) |
| `src/mcp_workspace/checks/branch_status_rendering.py` | step 3 |
| `src/mcp_workspace/workflows/task_tracker.py` | step 3 (`NOT_CHECKED`) |
| `src/mcp_workspace/github_operations/base_manager.py` | step 4 (`BranchHead`, `get_branch_head`, `get_behind_by`) |
| `src/mcp_workspace/github_operations/issues/branch_manager.py` | step 5 (`get_issue_branch_candidates`) |
| `src/mcp_workspace/checks/branch_status_ci.py` | step 8 |
| `src/mcp_workspace/checks/branch_status_polling.py` | steps 8, 10 |
| `src/mcp_workspace/toolset/checks.py` | step 11 |
| `tests/toolset/tool_schemas/check_branch_status.json` | step 11 |
| `src/mcp_workspace/toolset/reference.py` | step 12 (usage text) |
| `tests/test_reference_projects_mcp_tools.py`, `tests/test_reference_reads_at_ref.py` | step 12 (pinned usage text) |
| `README.md`, `docs/release-notes.md` | step 12 |

No other existing test file changes.

## Checks for every step

- `mcp__mcp-tools-py__run_format_code`, then `run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`, `run_ruff_check`, `run_lint_imports_check`, `run_tach_check` — all pass.
- `check_file_size(max_lines=750)`: no new violation; `checks/branch_status.py` and `README.md` ≤ 750 lines.
- New tests go in new files only. Existing tests stay unchanged except the files listed above.
- One commit per step (`git_commit` with explicit `paths`).
