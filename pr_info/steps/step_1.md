# Step 1 — Commit failure: stdout in error text + stdout fallback

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` only.
> TDD: write the tests first, then the code. Run `run_pylint_check`,
> `run_pytest_check` (`extra_args=["-n", "auto"]`) and `run_mypy_check`; all
> must pass. Run `run_format_code`. One commit for this step.

## WHERE

- `src/mcp_workspace/git_operations/commits.py`
- `tests/git_operations/test_commit_paths.py`

## WHAT

```python
_NOTHING_TO_COMMIT_PHRASES = (
    "nothing to commit", "nothing added to commit", "no changes added to commit",
)
_NOTHING_TO_COMMIT = "Nothing to commit for the given paths"

def _commit_failure(
    error: str,
    category: Literal["signing_failed", "commit_failed", "validation_failed", "nothing_to_commit"],
    returncode: int | None = None,
    stderr: str | None = None,
) -> CommitResult: ...

def _run_commit(
    repo: Repo, args: list[str], env: dict[str, str] | None = None
) -> CommitResult: ...
```

## HOW

- Move the inner `_failure` closure of `commit_paths` to module level as
  `_commit_failure` (same body, same debug log). Replace all uses.
- Use the `_NOTHING_TO_COMMIT` constant for the existing pre-check message.
- `commit_paths` calls `_run_commit(repo, ["--only", "-m", message.strip(), "--", *rel_paths])`
  instead of its inline commit + `rev_parse HEAD` block.
- Import `Repo` from `git` for the type hint.

## ALGORITHM (`_run_commit`)

```
rc, out, err = run_git_raw(repo, "commit", *args, env=env, literal_paths=True)
if rc != 0:
    stdout = out.decode("utf-8", "replace").strip()
    if any(p in stdout for p in _NOTHING_TO_COMMIT_PHRASES): return _commit_failure(_NOTHING_TO_COMMIT, "nothing_to_commit", rc, err)
    error = f"Git error creating commit: {err.strip()}" + (f"\n{stdout}" if stdout else "")
    return _commit_failure(error, _classify_commit_failure(err), rc, err)
_, head, _ = run_git_raw(repo, "rev_parse", "HEAD"); return success dict (hash[:7], returncode rc, stderr err)
```

## DATA

`CommitResult` unchanged. On failure `stderr` = git's stderr only; `error`
carries stderr then stdout.

## Tests (in `TestCommitPaths`, mocked `commits.run_git_raw` as in the existing tests)

- `test_commit_failure_includes_stdout`: responses `[(0, b" M README.md\0", ""), (1, b"hook output: rejected by policy", "")]`
  → `commit_failed`, `"hook output: rejected by policy" in error`,
  `error.startswith("Git error creating commit:")`, `stderr == ""`.
  The stdout must not contain any `_NOTHING_TO_COMMIT_PHRASES` entry.
- `test_commit_refusal_on_stdout_is_nothing_to_commit`: parametrize stdout over
  the three phrases (e.g. `b"nothing to commit, working tree clean"`) with rc 1
  → `nothing_to_commit`, `error == "Nothing to commit for the given paths"`.
- Existing `test_signing_failure_classified` / `test_other_commit_failure_classified`
  keep their sequences and must still pass.
