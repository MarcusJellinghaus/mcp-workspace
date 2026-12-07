# Summary — #464 perf(git_operations): close repos without GitPython's forced gc on Windows

## Problem

On Windows, GitPython's `Repo.close()` runs `gc.collect()` twice, and
`Repo.__del__` calls `close()` again: every repo `src` opens costs four full
garbage collections (0.13–0.42 s each, growing with the heap).
`get_branch_diff` opens 6 repos (8 on the remote fallback), `get_compact_diff`
opens 12. Under xdist, `tests/git_operations/test_diffs.py` exceeded the 30 s
`git_integration` limit.

## Design changes

1. **`_NoGcRepo` (new, private, `git_operations/core.py`)** — a `git.Repo`
   subclass whose `close()` does what GitPython's does minus the two
   `gc.collect()` calls:
   `if self.git: self.git.clear_cache(); gitdb.util.mman.collect()`.
   Overriding `close()` also covers `Repo.__del__`. No global patch of
   `git.Repo.close` — mcp_coder uses GitPython in the same process.
2. **Every repo `src` opens is a `_NoGcRepo`**: `safe_repo_context`,
   `open_repo_if_any` and `clone_repo` (which now clones through
   `_NoGcRepo.clone_from` and closes the result at once). Public annotations
   stay `Repo`.
3. **`gitdb` as an undeclared transitive dependency** (GitPython guarantees
   it): deptry `DEP003` ignore, mypy `ignore_missing_imports` override,
   import-linter `gitpython_isolation` contract forbids `gitdb` outside
   `git_operations.core`, and a row in the `docs/ARCHITECTURE.md`
   library-isolation table.
4. **One repo open per diff call.** New private
   `diffs._branch_diff(repo, base_branch, exclude_paths, ansi)` holds today's
   `get_branch_diff` body, with the current-branch / local-branch /
   remote-branch checks done inline on the open repo.
   `get_branch_diff` opens once; `get_compact_diff` opens once and calls
   `_branch_diff` twice (plain, ANSI). Public signatures and return values are
   unchanged. `branch_queries.py` is not touched. The other
   `is_git_repository` + `safe_repo_context` sites stay as they are.
5. **Boy Scout:** `_close_repo_safely` loses its dead `_proc` block and the
   always-true `hasattr(repo, "close")` check; it stays called once per open.
6. **Tests:** `test_diffs.py` builds its feature branch with GitPython
   directly (`commit_files`), not via `create_branch` / `commit_all_changes`.
   No `gc.freeze()`, no shared/scoped fixtures, no `time_limit` overrides.

Behaviour change is Windows-only (GitPython runs no gc in `close()`
elsewhere). No MCP tool API change.

## Files

| File | Change |
|------|--------|
| `src/mcp_workspace/git_operations/core.py` | modify — `_NoGcRepo`, openers use it, `_close_repo_safely` trimmed |
| `src/mcp_workspace/git_operations/remotes.py` | modify — `clone_repo` via `_NoGcRepo.clone_from` + close; drop `import git` |
| `src/mcp_workspace/git_operations/diffs.py` | modify — `_branch_diff`, `_local_branch_exists`; `get_branch_diff` opens once |
| `src/mcp_workspace/git_operations/compact_diffs.py` | modify — `get_compact_diff` opens once |
| `pyproject.toml` | modify — deptry `DEP003` ignore, mypy override for `gitdb` |
| `.importlinter` | modify — `gitpython_isolation` covers `gitdb` |
| `docs/ARCHITECTURE.md` | modify — `gitdb` row |
| `tests/git_operations/test_repo_close.py` | **new** — no-gc-on-close and folder-can-be-deleted tests |
| `tests/git_operations/test_edge_cases.py` | modify — patch `core._NoGcRepo` |
| `tests/git_operations/test_remotes.py` | modify — patch `core._NoGcRepo.clone_from`, assert close |
| `tests/git_operations/test_diffs.py` | modify — new behaviour and open-count tests (step 4), GitPython-direct setup (step 5) |
| `tests/git_operations/test_compact_diffs_integration.py` | modify — `get_compact_diff` open-count test (step 4) |
| `tests/git_operations/test_compact_diffs.py` | modify — `get_compact_diff` not-a-repository test (step 4) |

## Steps

1. `_NoGcRepo` + openers + gitdb config + no-gc test — `step_1.md`
2. `clone_repo` through `_NoGcRepo` — `step_2.md`
3. Folder-can-be-deleted test (Windows handle check) — `step_3.md`
4. One repo open in `get_branch_diff` / `get_compact_diff` — `step_4.md`
5. `test_diffs.py` setup without `create_branch` / `commit_all_changes` + time-limit check — `step_5.md`

## Checks after every step

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`,
`run_mypy_check`; plus `run_lint_imports_check`, `run_deptry_check`,
`run_vulture_check` where the step touches imports or config.
Format with `run_format_code` before committing.
