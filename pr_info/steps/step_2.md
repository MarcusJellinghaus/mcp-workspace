# Step 2 — `is_file_tracked` decides on the return code of `ls-files --error-unmatch`

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_2.md`).
> Step 1 (`git_move` passes `--`) is already committed. Implement step 2 only, test first:
> add the parametrized `is_file_tracked` test and the two new move rows, confirm the
> expected rows fail, then change `is_file_tracked`. Add the release-notes entry.
> Run format, pylint, pytest (`-n auto`) and mypy; all must pass. Produce exactly one commit.

## WHERE

- `tests/git_operations/test_file_tracking.py` — new module-level setup helper and new
  parametrized method in `TestFileTrackingOperations` (class already marked `git_integration`).
- `tests/file_tools/test_move_git_integration.py` — two rows added to the step-1 parametrize list.
- `src/mcp_workspace/git_operations/file_tracking.py` — `is_file_tracked`.
- `docs/release-notes.md` — new entry at the top.

## WHAT

Test helper and test:

```python
def _setup_special_names(repo: Repo, project_dir: Path) -> None:
    """Commit a.txt, ü.txt, -a.txt; stage ö.txt only; leave [ab].txt, -c.txt untracked."""

@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("a.txt", True),
        ("ü.txt", True),      # committed, non-ASCII
        ("ö.txt", True),      # staged only, non-ASCII
        ("-a.txt", True),     # tracked, leading dash
        ("[ab].txt", False),  # untracked; must not glob-match a.txt
        ("-c.txt", False),    # untracked, leading dash
    ],
)
def test_is_file_tracked_special_names(
    self, git_repo_with_commit: tuple[Repo, Path], name: str, expected: bool
) -> None:
```

Move test rows added (step-1 test, same method):

```python
[("a.txt", "-b.txt"), ("ü.txt", "moved_ü.txt"), ("-a.txt", "b.txt")]
```

Implementation — signature unchanged:

```python
def is_file_tracked(file_path: Path, project_dir: Path) -> bool:
```

## HOW

- Helper body:
  ```python
  with repo.config_writer() as config:
      config.set_value("core", "quotepath", "true")
  for name in ("a.txt", "ü.txt", "-a.txt", "ö.txt", "[ab].txt", "-c.txt"):
      (project_dir / name).write_text(f"content of {name}", encoding="utf-8")
  repo.git.add("--", "a.txt", "ü.txt", "-a.txt")   # never repo.index.add
  repo.index.commit("Add tracked files")
  repo.git.add("--", "ö.txt")                      # staged only
  ```
- Test body: `_setup_special_names(repo, project_dir)` then
  `assert is_file_tracked(project_dir / name, project_dir) is expected`.
- Implementation: in `is_file_tracked`, replace the inner `try: ... repo.git.ls_files(git_path) ...
  except GitCommandError: return False` block with the `run_git_raw` call below.
  `run_git_raw` is already imported from `.core`. Keep the outer
  `except (InvalidGitRepositoryError, GitCommandError)` and `except Exception` handlers
  unchanged (so `GitCommandError` stays imported). Update the docstring: tracked means known
  to the index (committed or staged); a directory containing tracked files counts as tracked.
- Release notes: insert directly under `# Release notes`:
  ```markdown
  ## Next minor release — move_file keeps git history for special names (#433)

  - `move_file` now uses `git mv` for tracked files with non-ASCII or leading-dash names, and for leading-dash destinations (was a filesystem move, losing the rename).
  ```

## ALGORITHM

```
if not a git repository: return False                      (unchanged)
git_path = _normalize_git_path(...); outside project → False (unchanged)
rc, _, err = run_git_raw(repo, "ls_files", "-z", "--error-unmatch", "--", git_path,
                         literal_paths=True)
if rc not in (0, 1): logger.debug("git ls-files exited %d for %s: %s", rc, git_path, err)
return rc == 0
```

## DATA

- `run_git_raw` → `(returncode: int, stdout: bytes, stderr: str)`; only `rc` decides,
  `err` is used only in the debug log.
- `is_file_tracked` → `bool`.

## Precondition

Before the implementation change, the `ü.txt`, `ö.txt` and `-a.txt` rows of
`test_is_file_tracked_special_names` and the `ü.txt` / `-a.txt` move rows must fail;
the other rows already pass (regression guards). If any of those five rows passes before
the fix, write one line to `pr_info/.blocked.txt` and stop.

After the change, `tests/git_operations/test_edge_cases.py::...::test_is_file_tracked_with_git_error`
must still pass unmodified (the mocked `repo.git.ls_files` raises `GitCommandError`, caught
by the outer handler). If it fails, write one line to `pr_info/.blocked.txt` and stop.

## Commit

`fix(git_operations): is_file_tracked handles non-ASCII and dash names`
