# Step 6 — Merge / cherry-pick guard on the temp-index route

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_6.md` only.
> Step 5 is done (`_needs_temp_index`, `_commit_via_temp_index`,
> `tests/git_operations/test_commit_paths_mode.py`). TDD: write the tests
> first, then the code. Run `run_pylint_check`, `run_pytest_check`
> (`extra_args=["-n", "auto"]`) and `run_mypy_check`; all must pass. Run
> `run_format_code`. One commit for this step.

## WHERE

- `src/mcp_workspace/git_operations/commits.py`
- `tests/git_operations/test_commit_paths_mode.py`

## WHAT

```python
_PARTIAL_COMMIT_STATE = (
    ("MERGE_HEAD", "cannot do a partial commit during a merge."),
    ("CHERRY_PICK_HEAD", "cannot do a partial commit during a cherry-pick."),
)
```

## HOW

- First action of `_commit_via_temp_index`, before `tempfile.mkdtemp()` and
  before any git call. A file-existence check only, so the mocked
  `run_git_raw` sequences don't change. `guard_operation` stays unchanged.
- Comment: the guard exists because a plain commit from a temp index, unlike
  `--only`, does not refuse a partial commit during a merge or cherry-pick.
- `commit_paths` docstring: add that the temp-index route refuses a commit
  during a merge or cherry-pick with git's wording (`commit_failed`).

## ALGORITHM

```
for name, msg in _PARTIAL_COMMIT_STATE:
    if (Path(repo.git_dir) / name).exists(): return _commit_failure(msg, "commit_failed")
```

`repo.git_dir` is per-worktree, so a linked worktree checks its own state files.

## DATA

`CommitResult` with `returncode=None`, `stderr=None` (no git call ran).

## Tests (`tests/git_operations/test_commit_paths_mode.py`, `git_integration` class)

Both call `commit_paths` directly — the `git_commit` tool's `guard_operation`
refuses a merge first.

1. merge in progress: second branch changes `b.txt`; `git merge --no-commit --no-ff <branch>`; `+x` on `x.sh` → `commit_failed`, `"cannot do a partial commit during a merge." in error`, HEAD unchanged, `MERGE_HEAD` exists.
2. cherry-pick in progress: conflicting `git cherry-pick` on `c.txt` (call with `with_exceptions=False` or `pytest.raises(GitCommandError)`; `cherry-pick -n` does not write `CHERRY_PICK_HEAD`); `+x` on `x.sh` → `commit_failed`, cherry-pick wording, HEAD unchanged, `CHERRY_PICK_HEAD` exists.
