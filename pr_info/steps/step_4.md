# Step 4 — One repo open in `get_branch_diff` and `get_compact_diff`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_4.md`.
> Steps 1–3 are done. TDD: add the tests below to
> `tests/git_operations/test_diffs.py` first, confirm the `_branch_diff` test
> fails, then implement. Public signatures and return values must not change.
> Do not modify `branch_queries.py`. Run pylint, pytest (`-n auto`), mypy,
> lint-imports and vulture; all must pass. One commit.

## WHERE

- `src/mcp_workspace/git_operations/diffs.py`
- `src/mcp_workspace/git_operations/compact_diffs.py`
- `tests/git_operations/test_diffs.py`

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

## Tests (add to `tests/git_operations/test_diffs.py`)

- `test_not_a_repository_returns_empty` (no marker — opening a non-repo
  spawns no git): parametrize over `get_branch_diff` / `get_compact_diff` and
  over a plain folder / a missing path; call with base `"main"`; assert `""`.
- `test_get_branch_diff_detached_head_returns_empty` (`git_integration`):
  `git_repo_with_commit`, `repo.git.checkout("--detach")`, assert
  `get_branch_diff(project_dir, "main") == ""`.
- `test_local_branch_error_falls_back_to_remote` (no marker, `MagicMock`
  repo): `active_branch.name = "feature"`; iterating `repo.branches` raises
  `GitCommandError("branch", 1)`; `repo.remotes` iterates to one remote named
  `origin` whose `refs` hold a ref named `origin/main`;
  `repo.git.diff.return_value = "DIFF"`. Assert
  `_branch_diff(repo, "main", None, False) == "DIFF"` and that
  `"origin/main...HEAD"` is among `repo.git.diff.call_args.args`.

## DATA

`str` — the diff, or `""` for every failure case, exactly as before.
