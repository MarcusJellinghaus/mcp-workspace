# Step 1 — Log the rebase conflict at INFO, only after a successful abort

Read [summary.md](./summary.md) first.

## LLM prompt

> Implement Step 1 of `pr_info/steps/summary.md` as described in `pr_info/steps/step_1.md`.
> TDD: first write the new unit tests and update the integration test, run them and
> see the new/changed ones fail, then change `rebase_onto_branch`, then add the
> release note. Use the MCP tools from `.claude/CLAUDE.md`. Run format, mypy, ruff
> and the pytest runs listed below; all must pass. Produce exactly one commit.

## Precondition

`src/mcp_workspace/git_operations/remotes.py` `rebase_onto_branch` still contains
`logger.warning("Skipping rebase: merge conflicts detected, aborting rebase")` inside
the `stopped_on_conflict` branch. If not, write one line to `pr_info/.blocked.txt`
and stop.

## WHERE

- `src/mcp_workspace/git_operations/remotes.py` — `rebase_onto_branch`, the
  `if result["status"] == "stopped_on_conflict":` block.
- `tests/git_operations/test_remotes.py` — `TestRebaseOntoBranch.test_rebase_onto_branch_conflict_in_linked_worktree`
  and a new class `TestRebaseOntoBranchConflictLogging` (no `git_integration` marker),
  placed directly after `TestRebaseOntoBranch`.
- `docs/release-notes.md` — new section at the top.

## WHAT

No signature changes: `rebase_onto_branch(project_dir: Path, target_branch: str) -> bool`.

New test helper and tests in `tests/git_operations/test_remotes.py`:

```python
def _rebase_with_conflict(abort_result: GitResult) -> bool: ...

class TestRebaseOntoBranchConflictLogging:
    def test_conflict_logs_info_not_warning(self, caplog: pytest.LogCaptureFixture) -> None: ...
    def test_abort_failure_logs_only_warning(self, caplog: pytest.LogCaptureFixture) -> None: ...
```

## HOW

Production code — replace the conflict block with:

```python
if result["status"] == "stopped_on_conflict":
    # Abort the rebase to restore original state
    abort = rebase_abort(project_dir)
    if abort["success"]:
        logger.info(
            "Rebase onto origin/%s stopped on merge conflicts"
            " - aborted, branch unchanged",
            target_branch,
        )
    else:
        logger.warning(
            "Failed to abort rebase: %s", abort["stderr"] or abort["error"]
        )
    return False
```

Leave the docstring and all other branches unchanged.

Tests:

- `_rebase_with_conflict` uses
  `patch.multiple("mcp_workspace.git_operations.remotes", is_git_repository=MagicMock(return_value=True), fetch_remote=MagicMock(return_value=True), rebase_start=MagicMock(return_value=<RebaseResult stopped_on_conflict>), rebase_abort=MagicMock(return_value=abort_result))`
  and returns `rebase_onto_branch(Path("repo"), "main")`.
- Import `GitResult` and `RebaseResult` from `mcp_workspace.git_operations.core`
  (next to the existing `StatusResult` import).
- Integration test `test_rebase_onto_branch_conflict_in_linked_worktree`:
  `caplog.at_level("WARNING")` → `caplog.at_level("INFO")`;
  `assert "merge conflicts detected" in caplog.text` →
  `assert "stopped on merge conflicts - aborted, branch unchanged" in caplog.text`.
  Keep `assert "Working tree:" not in caplog.text` and the abort/HEAD checks.

## ALGORITHM

```
abort = rebase_abort(project_dir)
if abort succeeded:
    INFO  "Rebase onto origin/<target> stopped on merge conflicts - aborted, branch unchanged"
else:
    WARNING "Failed to abort rebase: <stderr or error>"
return False
```

## DATA

Mock values (TypedDicts from `core.py`):

```python
stopped: RebaseResult = {"success": False, "error": None, "returncode": 1,
                         "stderr": "CONFLICT ...", "status": "stopped_on_conflict"}
abort_ok: GitResult = {"success": True, "error": None, "returncode": 0, "stderr": None}
abort_failed: GitResult = {"success": False, "error": "abort failed",
                           "returncode": 128, "stderr": "fatal: no rebase in progress"}
```

Test assertions (capture with `caplog.at_level("INFO")`):

- `test_conflict_logs_info_not_warning`: result `is False`; no record with
  `levelno >= logging.WARNING`; exactly one INFO record whose message contains
  `"stopped on merge conflicts - aborted, branch unchanged"` and `"origin/main"`.
- `test_abort_failure_logs_only_warning`: result `is False`; exactly one record at
  WARNING or above, containing `"Failed to abort rebase"`; no record contains
  `"stopped on merge conflicts"`.

## Release note

Add at the top of `docs/release-notes.md` (below `# Release notes`):

```markdown
## Next minor release — rebase conflict logged at INFO (#483)

- `rebase_onto_branch` logs a merge conflict at INFO (`Rebase onto origin/<target> stopped on merge conflicts - aborted, branch unchanged`), only after the abort succeeded; a failed abort logs only the `Failed to abort rebase: …` WARNING. Return type (`bool`) and the other WARNINGs are unchanged.
```

## Checks

```python
mcp__mcp-tools-py__run_format_code()
mcp__mcp-tools-py__run_mypy_check()
mcp__mcp-tools-py__run_ruff_check()
mcp__mcp-tools-py__run_pytest_check(markers=["not git_integration and not github_integration"], extra_args=["tests/git_operations/test_remotes.py"])
mcp__mcp-tools-py__run_pytest_check(markers=["git_integration"], extra_args=["tests/git_operations/test_remotes.py"])
mcp__mcp-tools-py__run_pytest_check(markers=["not git_integration and not github_integration"])
```

## Commit

`fix(git): log expected rebase conflict at INFO after successful abort (#483)` —
paths: `src/mcp_workspace/git_operations/remotes.py`,
`tests/git_operations/test_remotes.py`, `docs/release-notes.md`.
