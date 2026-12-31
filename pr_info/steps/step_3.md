# Step 3: real run

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_3.md`. Steps 1 and 2 are done.
> Implement step 3 only, test first. Produce one commit with all checks passing.

## WHERE

- `src/mcp_workspace/file_tools/replace.py`
- `src/mcp_workspace/file_tools/byte_writer.py`: optional `mode` for `write_bytes_atomically`
- `tests/file_tools/test_byte_writer.py`
- `src/mcp_workspace/git_operations/checkout_render.py`: module docstring only, to say the
  index read also serves `replace_in_files`
- `tests/file_tools/test_replace_write.py` (new)

## WHAT

```python
# byte_writer.py
def write_bytes_atomically(
    abs_path: Path, data: bytes, executable: bool, mode: int | None = None
) -> None

# replace.py
def run_replace(
    project_dir: Path, targets: Targets, regex: re.Pattern[str], replacement: str,
    *, dry_run: bool, expected_count: int | None,
) -> str
def _write_changes(project_dir: Path, changes: list[FileChange]) -> None
def _untracked(project_dir: Path, paths: list[str]) -> set[str] | None  # None: no git repo
def _format_result(targets: Targets, plan: Plan, untracked: set[str] | None) -> str
```

## HOW

- Lazy import inside `_untracked`: `open_checkout(project_dir, None)`, then `read_index()`;
  a path is untracked when `fold_path(path)` is not in the index.
- `write_bytes_atomically` with `mode`: create the temp file with `mode` (not the
  `executable` default, so it is never more open), `os.chmod(tmp, mode)` to undo the umask,
  then `os.replace`. A failing `chmod` leaves the destination untouched. `mode=None` behaves
  as before.
- Writing: `write_bytes_atomically(abs_path, data, executable=False,
  mode=stat.S_IMODE(mode))`, with no `chmod` after the swap. Unchanged files are not written.

## ALGORITHM

```
plan = plan_replacements(...); dry_run -> format_preview
expected_count differs -> ValueError with the actual count
any refusal -> ValueError listing the files (_fit_lines)
untracked = _untracked(changed paths)          # before the first write
write each change; on OSError: for every file up to and including the failed one whose
    content is not `old` (or is missing), write `old` back with its mode (same writer);
    raise OSError naming the failed file and any that could not be restored
```

## DATA

`Replaced N matches, M files changed`, then the file list (same order, size limit and
`(unchanged)` marker as the preview). Changed untracked files end in
`(not shown by git diff)`. Notes and skipped files as in the preview. Without a repository,
one line: `No git repository: git diff does not show these changes`. No matches:
`0 matches, nothing written`.

## TESTS

`tests/file_tools/test_replace_write.py`:

- files written, mixed line endings byte-exact, file mode kept (skip the mode assertion on
  Windows)
- unchanged file is not rewritten
- `expected_count` mismatch and read-only file: `ValueError`, nothing written
- zero matches: normal reply; with `expected_count=3` an error
- failing second write (monkeypatched): first file restored, error names the failed file
- failing restore: error names the file that could not be restored
- failing `chmod` on the second file (monkeypatched to fail once): that file is unchanged,
  the first is restored
- non-git project: the one-line note
- real-run reply (`_format_result`): header totals and per-file counts; largest count first;
  `(unchanged)` marker; with many files with long paths the reply stays within
  `RESULT_CHAR_LIMIT` (30,000 characters) and ends the list with `… N more files`

Marked `git_integration`: untracked and exposed gitignored files are marked, tracked files
are not.

`tests/file_tools/test_byte_writer.py`:

- with `mode`, the temp file already has that mode when `os.replace` is called, and so does
  the result, whatever the umask (e.g. `0o600`, `0o664`, `0o755`; skip on Windows)
- failing `chmod`: destination unchanged, no temp file left

Slow or integration tests: `tests/file_tools/test_replace_write.py` with `git_integration`.
