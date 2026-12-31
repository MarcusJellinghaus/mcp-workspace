# Step 4: register the tool

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_4.md`. Steps 1 to 3 are done.
> Implement step 4 only, test first. Produce one commit with all checks passing.

## WHERE

- `src/mcp_workspace/toolset/write.py` (also update its module docstring)
- `tests/toolset/test_replace_in_files.py` (new)
- `tests/toolset/tool_schemas/replace_in_files.json` (new)
- `tests/toolset/test_toolset.py`, `tests/test_tool_descriptions.py`,
  `tests/test_path_separator_invariant.py`, `tests/test_file_access_tools.py`

## WHAT

```python
@log_function_call
async def replace_in_files(
    pattern: str, replacement: str, glob: str,
    dry_run: bool = True, expected_count: int | None = None,
) -> str
```

Parameters are `Annotated[..., Field(description=...)]`, like the neighbouring tools.

## HOW

Register with `tool_spec(replace_in_files, group="workspace.write", read_only=False)`.

## ALGORITHM

```
regex = compile_replacement(pattern, replacement)
targets = list_targets(ctx.project_dir, glob)
real run: take ctx.file_locks for sorted, deduped str((project_dir / f).resolve()),
          leaving out symlinks, on an AsyncExitStack
return run_replace(...)     # synchronous, inside the locks
```

## Description must say

- Preview is the default, unlike `copy_reference_files` and `move_symbol`.
- Line by line: no replacement across lines; a line can be emptied but not removed.
- The line break is not part of the line, so `foo\s` can match in `search_files` at a line
  end but not here.
- Invalid regex is an error; inline flags such as `(?i)` work; any empty match refuses the
  call.
- Backslashes in `replacement` need doubling; a line break is written as the file's main
  ending.
- `expected_count` counts places, `search_files` counts matching lines.
- All or nothing on a failed write; a killed process can leave a partial result.
- Changed files `git diff` does not show are marked.
- A `Raises:` section with the phrases `not exposed read-write by .mcp-file-access` and
  `No write access`, as in `edit_file`.

## TESTS

- `test_replace_in_files.py`: default is a preview; real run with `expected_count`; real run
  takes the file locks and waits for a held one; preview takes none; compile error before
  listing.
- `test_toolset.py`: add to `EXPECTED` (`("workspace.write", False)`) and `ASYNC_TOOLS`.
- `test_tool_descriptions.py`: add to `WRITE_TOOLS`.
- Schema snapshot: `pattern`, `replacement`, `glob` (required strings), `dry_run` (boolean,
  default true), `expected_count` (integer or null, default null).
- `test_path_separator_invariant.py`: add a `_call_replace_in_files` preview to
  `GUARDED_TOOLS`, narrowed to the file-list lines.
- `test_file_access_tools.py`: dedicated cases through the registered tool (`make_tools`,
  awaited). Do not add it to `WRITE_TOOLS`: that matrix expects the exact single-path
  refusal message.
  - read-only file with matches: the preview lists it as refused; the real run raises
    `ValueError` and writes nothing
  - hidden ignored file, named by the glob: `0 matches`, file unchanged
  - exposed read-write ignored file: written
  - invalid rules file: the real run is refused, nothing written

Slow or integration tests: none.
