# Step 2 — Extract shared collection helpers in `branch_status.py` (no behaviour change)

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md`. Extract helpers from `collect_branch_status` so the remote collector (step 9) can reuse them. No behaviour change; existing tests must pass unchanged. Write the new tests first, then refactor, run all checks, commit once.

## WHERE

- Modified: `src/mcp_workspace/checks/branch_status.py`
- New test: `tests/checks/test_branch_status_shared_helpers.py`

## WHAT

```python
def _collect_issue_context(
    issue_manager: IssueManager, issue_number: int, trusted: frozenset[str]
) -> tuple[IssueData | None, CommentData | None]:
    """Fetch the issue and its last trusted ❌ comment; never raises."""

def _malformed_base(issue_data: IssueData | None) -> tuple[str, int] | None:
    """Return (base label 'MALFORMED (issue #N: '<first line>')', N), or None."""

class _PRSection(NamedTuple):
    pr_number: int | None
    pr_url: str | None
    pr_found: bool | None
    pr_mergeable: bool | None
    pr_mergeable_state: str | None
    non_green_checks: tuple[str, ...] | None
    non_green_checks_error: str | None
    rebase_needed: bool | None
    rebase_reason: str
    pr_feedback_text: str | None
    pr_feedback_blocks_merge: bool
    pr_feedback_undeterminable: bool

def _collect_pr_section(
    pr_manager: PullRequestManager | None,
    branch_name: str,
    ci_status: CIStatus,
    rebase_needed: bool | None,
    rebase_reason: str,
    trusted: frozenset[str],
) -> _PRSection:
    """PR info, unstable recheck, PR merge override, PR feedback."""

def _marked_comment_context(
    project_dir: Path,
    comment: CommentData,
    *,
    head_info: Callable[[], tuple[str, datetime] | None] | None = None,
) -> tuple[datetime | None, str | None, datetime | None, bool]:
```

## HOW

- `_collect_issue_context`: the two existing `try` blocks (`get_issue` with `IssueIdentityMismatchError` before the broad catch; `get_comments` + `is_trusted_author` filter + `find_latest_marked_comment`) moved verbatim.
- `collect_branch_status` keeps building `IssueManager` / `PullRequestManager` and calling `extract_issue_number_from_branch` inside its existing outer `try`, then calls `_collect_issue_context` when the number is not None.
- `_malformed_base`: the existing MALFORMED block (uses `_malformed_first_line`).
- `_collect_pr_section`: steps 9, 9b, 10, 11 of `collect_branch_status` verbatim; it calls `_collect_pr_info`, `_recheck_unstable`, `_apply_pr_merge_override`, `collect_pr_feedback` through `branch_status` module names so existing patches still apply.
- `_marked_comment_context`: `head = head_info() if head_info is not None else get_head_commit_info(project_dir)`; rest unchanged. `get_head_commit_info` stays a `branch_status` module global (tests patch it).
- `collect_branch_status` uses the helpers; its result must be identical.

## ALGORITHM (`_collect_pr_section`)

```
pr = _collect_pr_info(pr_manager, branch) if pr_manager else (None,)*5
mergeable, state, non_green, non_green_err = _recheck_unstable(pr_manager, ci_status, pr_number, ...)
rebase_needed, rebase_reason = _apply_pr_merge_override(rebase_needed, rebase_reason, mergeable if pr_found else None)
if pr_manager and pr_found and pr_number is not None: feedback = collect_pr_feedback(pr_manager, pr_number, trusted)
else: feedback = (None, False, pr_found is None)
return _PRSection(...)
```

## DATA

See signatures. `_PRSection` is module-private.

## Tests (write first)

`tests/checks/test_branch_status_shared_helpers.py`:
- `_collect_issue_context`: returns issue data and the latest trusted marked comment; an exception from `get_issue` → `(None, comment)`; `IssueIdentityMismatchError` → logged warning, `None` issue.
- `_malformed_base`: `None` for no issue / no error; `("MALFORMED (issue #7: 'a b')", 7)` for a malformed body.
- `_collect_pr_section`: `pr_manager=None` → `pr_found=None`, `pr_feedback_undeterminable=True`; PR found + mergeable + behind → rebase overridden to False.
- `_marked_comment_context(..., head_info=lambda: ("abc1234", dt))` uses that head and never calls `get_head_commit_info` (patch it to raise); `head_info=lambda: None` → `head_short_sha=None`, not stale.

## Precondition

If `checks/branch_status.py` exceeds 750 lines after this step, write one line to `pr_info/.blocked.txt` and stop.

## Commit

`refactor(checks): extract shared branch-status collection helpers`
