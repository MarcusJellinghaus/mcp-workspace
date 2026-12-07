# Step 2 — `clone_repo` through `_NoGcRepo`, closed after cloning

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md`.
> Step 1 is done (`core._NoGcRepo` exists). TDD: update the tests in
> `tests/git_operations/test_remotes.py` first, confirm they fail, then
> implement. Run pylint, pytest (`-n auto`), mypy, lint-imports, deptry and
> vulture; all must pass. One commit.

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

In `TestCloneRepo`, replace every patch target
`"mcp_workspace.git_operations.remotes.git.Repo.clone_from"` with
`"mcp_workspace.git_operations.core._NoGcRepo.clone_from"` (6 places).
In `test_clone_success` and `test_clone_into_empty_existing_dir` also assert
`mock_clone_from.return_value.close.assert_called_once_with()`.

## DATA

Unchanged: returns `None`; raises `ValueError` on bad input or clone failure.
