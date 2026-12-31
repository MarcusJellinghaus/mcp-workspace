# Step 3: real run

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_3.md`. Steps 1 and 2 are done.
> Implement step 3 only, test first. Produce one commit with all checks passing.

## WHERE

- `src/mcp_workspace/file_tools/replace.py`
- `src/mcp_workspace/git_operations/checkout_render.py`: module docstring only, to say the
  index read also serves `replace_in_files`
- `tests/file_tools/test_replace_write.py` (new)

## WHAT

```python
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
- Writing: `write_bytes_atomically(abs_path, data, executable=False)`, then
  `os.chmod(abs_path, stat.S_IMODE(mode))`. Unchanged files are not written.

## ALGORITHM

```
plan = plan_replacements(...); dry_run -> format_preview
expected_count differs -> ValueError with the actual count
any refusal -> ValueError listing the files (_fit_lines)
untracked = _untracked(changed paths)          # before the first write
write each change; on OSError: for every file up to and including the failed one whose
    content is not `old` (or is missing), write `old` and its mode back;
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
- failing `chmod` triggers the restore
- non-git project: the one-line note

Marked `git_integration`: untracked and exposed gitignored files are marked, tracked files
are not.

Slow or integration tests: `tests/file_tools/test_replace_write.py` with `git_integration`.
