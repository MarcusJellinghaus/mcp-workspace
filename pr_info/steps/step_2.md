# Step 2 — `clone_repo` through `_NoGcRepo`, closed after cloning

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md`.
> Step 1 is done (`core._NoGcRepo` exists). TDD, in this order:
> 1. Red: add only the `close` assertions to `test_clone_success` and
>    `test_clone_into_empty_existing_dir`, keeping their current patch target
>    `remotes.git.Repo.clone_from`, so no real clone can run. Confirm exactly
>    these two tests fail (today's `clone_repo` never closes the repo).
> 2. Green: implement `clone_repo`, and in the same edit retarget all six
>    patches to `core._NoGcRepo.clone_from`. Never run the retargeted tests
>    against the old `clone_repo`: its call to `git.Repo.clone_from` would
>    bypass the patch and clone `https://github.com/org/repo.git` for real.
>
> Run pylint, pytest (`-n auto`), mypy, lint-imports, deptry and vulture; all
> must pass. One commit.

## WHERE

- `src/mcp_workspace/git_operations/remotes.py`
- `tests/git_operations/test_remotes.py` (class `TestCloneRepo`)

## WHAT

`clone_repo(url: str, target_path: Path) -> None` — signature, validation,
credential scrubbing and the raise-outside-`except` pattern unchanged.

Imports: add `_NoGcRepo` and `_close_repo_safely` to the `from .core import
(...)` block; remove `import git` (its only use was `git.Repo.clone_from`).
Keep `from git import Repo` (used in annotations).

## ALGORITHM

```
try:
    repo = _NoGcRepo.clone_from(url, str(target_path))   # classmethod -> returns _NoGcRepo
    _close_repo_safely(repo)                             # previously never closed
except GitCommandError as e:
    error_msg = scrubbed message                         # unchanged
```

`clone_from` is annotated `-> Repo` upstream; `_close_repo_safely` takes
`Repo`, so no narrowing is needed.

## Tests

Red (before the `src` change): in `test_clone_success` and
`test_clone_into_empty_existing_dir` assert
`mock_clone_from.return_value.close.assert_called_once_with()`; the patch
target stays `remotes.git.Repo.clone_from`. These two tests, and only these,
are the confirmed failures.

Green (together with the `src` change): in `TestCloneRepo`, replace every patch
target `"mcp_workspace.git_operations.remotes.git.Repo.clone_from"` with
`"mcp_workspace.git_operations.core._NoGcRepo.clone_from"` (6 places). This
retarget is needed because `remotes.py` no longer imports `git`.

## DATA

Unchanged: returns `None`; raises `ValueError` on bad input or clone failure.
