# Step 5 — `test_diffs.py`: build the feature branch with GitPython directly

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_5.md`.
> Steps 1–4 are done. Test-only refactor: keep every test and what it
> asserts. Then run pylint, pytest (`-n auto`) and mypy; all must pass.
> Run `run_pytest_check(extra_args=["-n", "auto", "--durations=25",
> "tests/git_operations"])`. If a test still fails the `git_integration`
> 30 s limit after one re-run, write one line to `pr_info/.blocked.txt`
> (test names and durations) and stop — do not raise the limit or add
> `time_limit`. One commit.

## WHERE

- `tests/git_operations/test_diffs.py`

## WHAT

```python
def _add_feature_commit(repo: Repo) -> str:
    """Branch ``feature`` off HEAD, commit feature.py on it, return the base branch name."""

@pytest.fixture
def feature_repo(git_repo_with_commit: tuple[Repo, Path]) -> tuple[Path, str]:
    """Repo on ``feature`` with one commit over its base; returns (project_dir, base_branch)."""
```

Function-scoped only: no class/module/session fixture, no copied template
repo, no `gc.freeze()`.

## ALGORITHM

```
_add_feature_commit(repo):
    base = repo.active_branch.name
    repo.git.config("core.autocrlf", "false")
    repo.git.checkout("-b", "feature")
    commit_files(repo, {"feature.py": "# Feature file"}, "Add feature file")   # from tests/git_operations/conftest.py
    return base
```

Rewrite:

- `test_get_branch_diff`, `test_get_branch_diff_with_base_branch`
  (keep both), `test_get_branch_diff_ansi_false_returns_plain_text`,
  `test_get_branch_diff_ansi_parameter_accepted` → use `feature_repo`; same
  assertions (`"feature.py"` / `"# Feature file"` in diff; no `"\x1b["` for
  `ansi=False`; `str` for `ansi=True`).
- `test_get_branch_diff_falls_back_to_remote` keeps `git_repo_with_remote`:
  push `main`, `base = _add_feature_commit(repo)`, `repo.git.branch("-D", base)`,
  `assert branch_exists(project_dir, base) is False`, then the same diff
  assertions.
- Other tests unchanged. Remove the now-unused imports of `create_branch`,
  `commit_all_changes` and (if unused) `get_current_branch_name`.

## DATA

None (test only).
