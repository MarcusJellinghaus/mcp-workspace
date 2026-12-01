# Summary — is_file_tracked reports non-ASCII paths as untracked (#433)

## Problem

`is_file_tracked` (`src/mcp_workspace/git_operations/file_tracking.py`) substring-matches
the text output of `git ls-files <path>`. For non-ASCII names this fails:

- `core.quotePath=true` (git default) prints `ü.txt` as `"\303\274.txt"`.
- On Windows with legacy filesystem encoding, GitPython decodes output as `mbcs`.

Effect: `move_file` moves a tracked `ü.txt` with a filesystem move instead of `git mv`,
losing rename tracking.

`git_move` has a related bug: `git mv <src> <dest>` without `--` parses a dash-prefixed
path (`-a.txt`, `-b.txt`) as an option → exit 129 → `move_file` falls back to a
filesystem move with an ERROR log.

## Design changes

| Area | Before | After |
|---|---|---|
| `is_file_tracked` decision | substring match on decoded text of `ls-files <path>` | return code of `ls-files -z --error-unmatch -- <path>` via `run_git_raw(..., literal_paths=True)`; `0` → tracked, else not tracked; codes other than 0/1 logged at debug |
| Pathspec handling in `is_file_tracked` | glob pathspec, no `--` | literal pathspec (`GIT_LITERAL_PATHSPECS=1`) and `--` separator |
| `git_move` | `repo.git.mv(src, dest)` | `repo.git.mv("--", src, dest)` |

Design notes:

- Bytes + return code remove both quoting and decoding from the decision; no output parsing.
- `run_git_raw` does not raise on nonzero exit, so the inner `except GitCommandError`
  in `is_file_tracked` is removed. The outer handlers (incl. the broad `except Exception`
  with its TODO) stay unchanged.
- Semantics unchanged otherwise: tracked / staged-only / deleted-from-worktree → True;
  untracked / ignored / nonexistent → False; a directory containing tracked files → True.
- Out of scope: case-only mismatches on case-insensitive filesystems, macOS NFD/NFC,
  narrowing the broad `except Exception`.
- No new modules, functions, or public API changes. Public signatures stay:
  `is_file_tracked(file_path: Path, project_dir: Path) -> bool`,
  `git_move(source_path: Path, dest_path: Path, project_dir: Path) -> bool`.

## Files modified

| File | Change |
|---|---|
| `src/mcp_workspace/git_operations/file_tracking.py` | `git_move`: add `--` (step 1); `is_file_tracked`: `run_git_raw` + return code (step 2) |
| `tests/file_tools/test_move_git_integration.py` | one parametrized `move_file` test for special names (step 1 creates it, step 2 adds rows) |
| `tests/git_operations/test_file_tracking.py` | one parametrized `is_file_tracked` test over special names (step 2) |
| `docs/release-notes.md` | one-line release-notes entry (step 2) |

No files or folders are created besides `pr_info/steps/`.

## Steps

1. `git_move` passes `--` before source and destination — test: move `a.txt` → `-b.txt` uses git.
2. `is_file_tracked` decides on the return code of `ls-files --error-unmatch` — tests:
   parametrized `is_file_tracked` table, plus move rows for `ü.txt` and `-a.txt`; release notes.

Step order matters: fixing `git_move` first means that after step 2 a tracked `-a.txt`
(now reported as tracked) already moves via `git mv` instead of hitting exit 129.

## Test constraints (apply to all steps)

- Pin `core.quotepath` to `true` in each test repo's local config (a global
  `quotePath=false` would mask the bug). Do not depend on `PYTHONLEGACYWINDOWSFSENCODING`.
- Stage with `repo.git.add("--", ...)`, never `repo.index.add` (under legacy filesystem
  encoding `repo.index.add` writes cp1252 bytes into the index). `repo.index.commit`
  afterwards is fine.
- Tests that start git need the `git_integration` marker — both test files/classes
  already carry it.
- Checks: `run_format_code`, `run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`,
  `run_mypy_check`.
