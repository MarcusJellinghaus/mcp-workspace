# Step 4 — One repo open in `get_branch_diff` and `get_compact_diff`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_4.md`.
> Steps 1–3 are done. TDD: add the tests below to
> `tests/git_operations/test_diffs.py`,
> `tests/git_operations/test_compact_diffs_integration.py` and
> `tests/git_operations/test_compact_diffs.py` first. Confirm that the
> `_branch_diff` test and the two open-count tests fail, then implement. Public signatures and return values must not change.
> Do not modify `branch_queries.py`. Run pylint, pytest (`-n auto`), mypy,
> lint-imports and vulture; all must pass. One commit.

## WHERE

- `src/mcp_workspace/git_operations/diffs.py`
- `src/mcp_workspace/git_operations/compact_diffs.py`
- `tests/git_operations/test_diffs.py`
- `tests/git_operations/test_compact_diffs_integration.py`
- `tests/git_operations/test_compact_diffs.py`

## WHAT

```python
# diffs.py
def _local_branch_exists(repo: Repo, name: str) -> bool:
    """True if a local branch ``name`` exists; False on any error (caller falls back to origin)."""

def _branch_diff(
    repo: Repo, base_branch: str, exclude_paths: list[str] | None, ansi: bool
) -> str:
    """Diff HEAD against base_branch on an open repo; "" on any failure."""

def get_branch_diff(project_dir, base_branch=None, exclude_paths=None, ansi=False) -> str  # unchanged signature

# compact_diffs.py
def get_compact_diff(project_dir, base_branch, exclude_paths=None) -> str  # unchanged signature
```

Imports: `diffs.py` drops `from .branch_queries import ...`; imports
`has_origin` from `.core` and `NoSuchPathError` from `git.exc`; keeps
`is_git_repository` (used by `get_git_diff_for_commit`).
`compact_diffs.py` replaces `from .diffs import get_branch_diff` with
`from .diffs import _branch_diff` and adds `from .core import safe_repo_context`.

## ALGORITHM

```
_branch_diff(repo, base, excludes, ansi):
    try:
        current = repo.active_branch.name  (TypeError = detached HEAD -> log, return "")
        if current == base: return ""
        if not _local_branch_exists(repo, base):
            if has_origin(repo) and f"origin/{base}" in [r.name for r in repo.remotes.origin.refs]:
                base = f"origin/{base}"
            else: log error; return ""
        build diff_args exactly as today; run repo.git.diff (LC_ALL=C.UTF-8 off Windows); return str(output)
    except GitCommandError / Exception: log; return ""          # moved from get_branch_diff

get_branch_diff: if base is None: log "base_branch is required..."; return ""
    try: with safe_repo_context(dir) as repo: return _branch_diff(repo, base, excludes, ansi)
    except (InvalidGitRepositoryError, NoSuchPathError): log not a repo; return ""
    except Exception: log; return ""

get_compact_diff:
    try: with safe_repo_context(dir) as repo:
        plain = _branch_diff(repo, base, excludes, False); if not plain: return ""
        ansi_diff = _branch_diff(repo, base, excludes, True)
    except Exception: log; return ""
    return render_compact_diff(plain, ansi_diff)          # after the repo is closed
```

Preserved: empty/blank base matches no branch or ref → `""`; an error in the
local-branch check falls through to the remote fallback; a non-repo or missing
path → `""`; detached HEAD → `""`. Log messages may differ.

## Tests

Open-count pattern, as in `tests/git_operations/test_ref_snapshot.py`
(`patch(_CLOSE_TARGET, wraps=_REAL_CLOSE)`): patch
`"mcp_workspace.git_operations.core._close_repo_safely"` with
`wraps=core._close_repo_safely`. `safe_repo_context` calls it once per open,
so `call_count` is the number of repos opened. Setup: `git_repo_with_commit`,
`repo.git.config("core.autocrlf", "false")`, base =
`repo.active_branch.name`, `repo.git.checkout("-b", "feature")`,
`commit_files(repo, {"feature.py": "# Feature file"}, "Add feature file")`
(from `.conftest`). Do the setup before the patch starts.

`tests/git_operations/test_diffs.py`:

- `test_get_branch_diff_opens_repo_once` (`git_integration`, inside
  `TestDiffOperations`): with the setup above and the patch active, call
  `get_branch_diff(project_dir, base)`. Assert that the diff contains
  `"feature.py"` and that `close.call_count == 1`.
- `test_get_branch_diff_detached_head_returns_empty` (`git_integration`,
  inside `TestDiffOperations`): the setup above (base branch exists under
  the name `base`, `feature` holds one commit over it), then
  `repo.git.checkout("--detach", "feature")`. Assert
  `get_branch_diff(project_dir, base) == ""`. Without the detached-HEAD
  check, `base...HEAD` would contain `feature.py`, so the test fails if that
  check is lost.
- The next two tests have no marker. Make them module-level functions,
  outside the class-level `@pytest.mark.git_integration` `TestDiffOperations`:
  - `test_branch_diff_not_a_repository_returns_empty` (opening a non-repo
    spawns no git): parametrize over a plain folder / a missing path; call
    `get_branch_diff(path, "main")`; assert `""`.
  - `test_local_branch_error_falls_back_to_remote` (`MagicMock` repo):
    `repo.active_branch.name = "feature"`; iterating `repo.branches`
    raises `GitCommandError("branch", 1)`
    (`repo.branches.__iter__.side_effect`). Build `origin = MagicMock()`,
    then `origin.name = "origin"`; `ref = MagicMock()`, then
    `ref.name = "origin/main"` — assign `.name` after construction,
    `MagicMock(name=...)` does not set it. Set both
    `repo.remotes.__iter__.return_value = iter([origin])` (read by
    `has_origin`) and `repo.remotes.origin.refs = [ref]` (read by the
    fallback); `repo.git.diff.return_value = "DIFF"`. Assert
    `_branch_diff(repo, "main", None, False) == "DIFF"` and that
    `"origin/main...HEAD"` is among `repo.git.diff.call_args.args`.

`tests/git_operations/test_compact_diffs_integration.py` (git repos; each
class there is marked `@pytest.mark.git_integration`):

- `test_get_compact_diff_opens_repo_once` (`@pytest.mark.git_integration`,
  module-level or in a new marked class): with the same setup and patch,
  call `get_compact_diff(project_dir, base)`. Assert that the result
  contains `"feature.py"` and that `close.call_count == 1`.

`tests/git_operations/test_compact_diffs.py` (synthetic inputs, no git
repos):

- `test_compact_diff_not_a_repository_returns_empty` (no marker,
  module-level): parametrize over a plain folder / a missing path; call
  `get_compact_diff(path, "main")`; assert `""`. Opening a non-repo spawns
  no git and builds no repo.

## DATA

`str` — the diff, or `""` for every failure case, exactly as before.
