# Step 1 — `_NoGcRepo`: close repos without forced gc

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md`.
> TDD: write the test in `tests/git_operations/test_repo_close.py` first,
> confirm it fails, then implement. Run pylint, pytest (`-n auto`), mypy,
> lint-imports, deptry and vulture; all must pass. One commit.

## WHERE

- `src/mcp_workspace/git_operations/core.py`
- `pyproject.toml`, `.importlinter`, `docs/ARCHITECTURE.md`
- `tests/git_operations/test_repo_close.py` (new)
- `tests/git_operations/test_edge_cases.py`

## WHAT

```python
# core.py
import gitdb.util

class _NoGcRepo(Repo):
    """Repo whose close() skips GitPython's forced gc.collect() on Windows."""

    def close(self) -> None: ...
```

`safe_repo_context` and `open_repo_if_any` construct `_NoGcRepo(path,
search_parent_directories=False)` instead of `Repo(...)`. Return annotations
stay `Repo` / `Repo | None`.

`_close_repo_safely(repo: Repo) -> None` — unchanged signature and once-per-open
use; body becomes `try: repo.close()` / `except Exception` → `logger.debug(...)`.
Remove the `_proc` block (dead: `git.cmd.Git` has no `_proc`) and the
`hasattr(repo, "close")` check.

## ALGORITHM

```
close():
    if self.git:                    # __del__ also runs on a half-built object when Repo() fails
        self.git.clear_cache()      # ends the persistent cat-file processes
        gitdb.util.mman.collect()   # releases unused memory maps
    # no gc.collect(): it costs a full collection per call on Windows
```

Docstring of `_NoGcRepo`: why the gc is skipped (cost grows with the heap),
that overriding `close()` also covers `Repo.__del__`, and that it is a
subclass, not a patch of `git.Repo.close`, because mcp_coder shares GitPython
in the same process.

## Config

- `pyproject.toml`:
  ```toml
  [tool.deptry.per_rule_ignores]
  # gitdb: imported by git_operations.core; GitPython depends on it, so it is always installed.
  DEP003 = ["gitdb"]
  ```
  and
  ```toml
  [[tool.mypy.overrides]]
  module = ["gitdb", "gitdb.*"]
  ignore_missing_imports = true  # gitdb ships no type information
  ```
- `.importlinter`, contract `gitpython_isolation`: add `gitdb` to
  `forbidden_modules`, add `mcp_workspace.git_operations.core -> gitdb` to
  `ignore_imports`; comment: `git` only in `git_operations`, `gitdb` only in
  `git_operations.core` (repo close without gc).
- `docs/ARCHITECTURE.md`, library-isolation table, after the `git` row:
  `| `gitdb` (via GitPython) | git_operations/core.py | Repo close without GitPython's forced gc |`

## Tests

`tests/git_operations/test_repo_close.py`, module marked
`pytestmark = pytest.mark.git_integration`.

`test_close_runs_no_gc`, parametrized over `"safe_repo_context"` and
`"open_repo_if_any"`:

```
build repo: tmp_path/"repo", git.Git(path).init()   # never a plain Repo (its __del__ would count)
real_collect = gc.collect; real_collect()            # flush garbage from earlier tests
with patch("gc.collect", side_effect=counting function returning 0):
    open via the parametrized opener; assert isinstance(repo, core._NoGcRepo)
    ref = weakref.ref(repo); close (context exit, or _close_repo_safely for open_repo_if_any)
    del repo; real_collect()                         # runs __del__ -> close()
assert count == 0 and ref() is None
```

The `isinstance` assertion matters: on Linux GitPython runs no gc anyway, so
the count alone proves nothing there.

`tests/git_operations/test_edge_cases.py`: change both
`@patch("mcp_workspace.git_operations.core.Repo")` to
`@patch("mcp_workspace.git_operations.core._NoGcRepo")` (patching `Repo` no
longer reaches `safe_repo_context`).

## DATA

No new return values. `_NoGcRepo` instances are `Repo` instances.
