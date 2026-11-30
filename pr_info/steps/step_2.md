# Step 2 — Nothing-to-commit pre-check against HEAD / empty tree

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md` only.
> Run the precondition probes first. TDD: write the tests first, then the
> code. Run `run_pylint_check`, `run_pytest_check` (`extra_args=["-n", "auto"]`)
> and `run_mypy_check`; all must pass. Run `run_format_code`. Delete `.scratch/`.
> One commit for this step.

## Preconditions (scratch probe)

Write `.scratch/test_probe.py` (`@pytest.mark.git_integration`, uses
`run_git_raw` on a `tmp_path` repo) and run it with
`run_pytest_check(extra_args=["-p", "no:cacheprovider", ".scratch/test_probe.py"])`:

1. Unborn repo: `run_git_raw(repo, "rev_parse", "--verify", "-q", "HEAD", literal_paths=True)` → rc 1, empty stdout, empty stderr.
2. Unborn repo: `run_git_raw(repo, "hash_object", "-t", "tree", "--stdin", literal_paths=True)` → rc 0, stdout `4b825dc642cb6eb9a060e54bf8d69288fbee4904`.
3. Repo with a commit: `run_git_raw(repo, "diff", "--quiet", "--no-ext-diff", "--ignore-submodules=dirty", "HEAD", "--", "ghost.txt", literal_paths=True)` → rc 0; same for `":(glob)*.txt"`.

If any result differs, write one line to `pr_info/.blocked.txt` naming the
probe and its actual result, and stop.

## WHERE

- `src/mcp_workspace/git_operations/commits.py`
- `tests/git_operations/test_commit_paths.py`

## WHAT

```python
def _base_tree(repo: Repo) -> tuple[str, bool] | CommitResult:
    """Return (base, unborn): "HEAD" or the empty tree's SHA; a failure result on error."""

def _change_check(rc: int, err: str) -> CommitResult | None:
    """None if rc == 1 (changes); nothing_to_commit if rc == 0; commit_failed otherwise."""
```

## HOW

In `commit_paths`, after the untracked-path check:
- Remove the `if not entries: ... nothing_to_commit` branch (status keeps only
  the untracked validation).
- Call `_base_tree(repo)`; return its result if it is a failure dict.
- Run the pre-check, apply `_change_check`, then `_run_commit` as in step 1.
- Update the `commit_paths` docstring `Note`: nothing-to-commit is decided by
  `git diff --quiet <HEAD|empty tree> -- <paths>`; a path git doesn't know is
  `nothing_to_commit` only when no other given path has a change; mixed with a
  changed path, `git commit --only` fails with `pathspec ... did not match` →
  `commit_failed`.

## ALGORITHM

```
rc, out, err = run_git_raw(repo, "rev_parse", "--verify", "-q", "HEAD", literal_paths=True)
if rc == 0: base, unborn = "HEAD", False
elif rc == 1 and not out.strip() and not err.strip(): rc2, tree, err2 = run_git_raw(repo, "hash_object", "-t", "tree", "--stdin", literal_paths=True); fail on rc2 != 0; base, unborn = tree, True
else: return _commit_failure(f"git rev-parse failed: {err.strip()}", "commit_failed", rc, err)
rc, _, err = run_git_raw(repo, "diff", "--quiet", "--no-ext-diff", "--ignore-submodules=dirty", base, "--", *rel_paths, literal_paths=True)
if (failure := _change_check(rc, err)) is not None: return failure
```

`_change_check` messages: rc 0 → `_NOTHING_TO_COMMIT`; other → `f"git diff failed: {err.strip()}"`.

## DATA

`_base_tree` returns `("HEAD", False)` or `("<empty tree sha>", True)`; the
`unborn` flag is used in step 5.

## Tests (`tests/git_operations/test_commit_paths.py`)

Update mocked sequences (order: status, rev-parse --verify, diff --quiet, commit):
- `test_signing_failure_classified`: `[(0, b" M README.md\0", ""), (0, b"<40-hex sha>", ""), (1, b"", ""), (128, b"", "error: gpg failed to sign the data")]`.
- `test_other_commit_failure_classified`: same shape with its `R ` status entry and `(1, b"", "error: hook rejected")`.
- The two step-1 mocked tests: insert `(0, b"<sha>", "")` and `(1, b"", "")` before the commit response.

New mocked test (patch `mcp_workspace.git_operations.commits.run_git_raw`
with a `side_effect` list, as the existing mocked tests do):
- `test_rev_parse_failure_is_commit_failed`: `[(0, b" M README.md\0", ""), (128, b"", "fatal: not a git repository")]`
  → `commit_failed`, `returncode == 128`, `stderr == "fatal: not a git repository"`, no further call
  (not the unborn case: rc ≠ 1 / stderr non-empty).

New integration tests (`git_integration` class):
- `test_staged_only_change_is_committed`: stage new content of `a.txt`, worktree equals index → success, `_head_files == {"a.txt"}`.
- `test_reverted_worktree_is_nothing_to_commit`: stage `a2`, then write `a` back to the worktree (`MM`) → `nothing_to_commit`; the staged `a2` stays staged.
- `test_missing_path_with_changed_path_is_commit_failed`: `[a.txt (changed), ghost.txt]` → `commit_failed`.
- Existing `test_unborn_head`, `test_missing_path_is_nothing_to_commit`,
  `test_magic_pathspec_is_literal`, `test_unmodified_path_is_nothing_to_commit` must still pass.
