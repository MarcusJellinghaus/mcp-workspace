# Step 7 — Tools: `output` parameter, descriptions, snapshots, end-to-end size test, release notes

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step
(`pr_info/steps/step_7.md`) test-first: write the tests, see them fail,
implement, and make all checks pass. One commit.

## WHERE

- `src/mcp_workspace/toolset/read.py` (`search_files` tool)
- `src/mcp_workspace/toolset/reference.py` (`search_reference_files`: both `at_ref` and `local`)
- `tests/test_reference_search_mcp_tools.py`
- `tests/test_reference_search_at_ref.py`
- `tests/toolset/tool_schemas/search_files.json`, `tests/toolset/tool_schemas/search_reference_files.json`
- New: `tests/toolset/test_search_result_size.py`
- `docs/release-notes.md`

## WHAT

New parameter on both tools, placed after `max_result_lines`:

```python
output: Annotated[
    Literal["matches", "files"],
    Field(description=(
        '"matches" (default): matching lines in `details`. "files": only the '
        "paths of matching files in `files`, plus `total_matches`; "
        "context_lines and max_result_lines have no effect. No effect "
        "without `pattern`."
    )),
] = "matches",
```

Keep the `-> dict[str, Any]` annotation.

## HOW

- `read.py`: pass `output=output` to `search_files_util`.
- `reference.py`: pass `output` to `search_paths(..., output=output)` in
  `at_ref` and to `search_files_util(..., output=output)` in `local`.
- Descriptions on both tools:
  - `max_result_lines`: replace "Hard cap on total output lines" with
    "Character budget for match text: max_result_lines × 120 characters
    (default 200). No effect with output="files"."
  - `context_lines`: add "No effect with output="files"."
  - Docstring "Returns": every result stays within an internal limit of 30,000
    characters, which no parameter lifts. When `truncated`, the result holds
    what fits plus `total_files`, `matched_files` (top 20 as file + count),
    `folders` (match counts per folder) and `hints` (pasteable parameter changes
    that narrow the search). `skipped_files` lists the first 20, with
    `total_skipped_files`.
- Snapshots: add the `output` property (`enum` of both values, default
  `"matches"`) to both JSON files, in the format the snapshot test produces.
- `docs/release-notes.md`: new top section
  `## Next minor release — search_files: size limit and narrowing hints (#515)`
  with these bullets:
  - the 30,000-character limit (`warning` / `freshness` exempt);
  - the truncated summary keys;
  - `matched_files` is now `{"file", "count"}`, top 20 — a breaking change for
    callers that read `lines` (reverses #130);
  - `output="files"`;
  - the `skipped_files` cap;
  - glob-only `folders`;
  - the corrected `max_result_lines` description.

## ALGORITHM

None (parameter plumbing).

## DATA

The tool results are the engine results of steps 1–6, unchanged.

## Tests

- `test_reference_search_mcp_tools.py`: add `output="matches"` to the three
  `assert_called_once_with`. Add one test calling with `output="files"` that
  asserts it reaches `search_files_util`.
- `test_reference_search_at_ref.py`: `output="files"` on the `hits_work`
  fixture → `files == ["a/x.txt", "b.txt", "c.txt"]` in ls-tree order,
  `mode == "content_search"`.
- Snapshot test passes with the updated JSON files.
- `tests/toolset/test_search_result_size.py` (end to end, same server setup as
  `tests/test_tool_output_schema.py`, through
  `create_connected_server_and_client_session`):
  - many files with escape-heavy and non-ASCII matching lines,
    `max_results=100_000`, `max_result_lines=100_000`, `context_lines=5` →
    `len(result.content[0].text) <= 30_000`, `structuredContent["truncated"]`,
    and `structuredContent["hints"]` non-empty;
  - the same files with `output="files"` → text ≤ 30,000;
  - glob-only over the same files → text ≤ 30,000.
