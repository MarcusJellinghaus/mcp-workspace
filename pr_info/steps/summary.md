# `replace_in_files` (#534): summary

A new writing tool: regex find and replace across the files matching a glob, line by line.
Preview by default. A real run writes all files or none. The GitHub issue #534 holds the full
requirements; the step files repeat what each step needs.

## Architecture and design

- **One new module, `file_tools/replace.py`**, holds matching, writing and the reply text.
- **`toolset/write.py`** registers the tool (group `workspace.write`, `read_only=False`) and
  takes the file locks. No new tool group, and no `server.py` change.
- **Layering is unchanged.** `file_tools` does not import `toolset`. The git index read is a
  lazy import of `git_operations`, so startup stays free of GitPython.

Reused, not rebuilt:

| Need | Existing code |
|---|---|
| File list | `file_access.list_accessible_files` |
| Glob matching | `search._match_glob`, `search._glob_note` |
| Write check per file | `file_access.require_access` |
| Main line ending | `line_endings.target_newline` |
| Writing | `byte_writer.write_bytes_atomically`, extended with an optional `mode` |
| Tracked files | `checkout_render.open_checkout` + `CheckoutRepo.read_index` |
| Size limit, skip cap | `search_limits.RESULT_CHAR_LIMIT`, `SKIPPED_LIMIT` |

Flow:

```
toolset: compile_replacement -> list_targets -> (real run: lock every target) -> run_replace
file_tools: plan_replacements (all new bytes in memory)
              preview  -> format_preview
              real run -> checks -> read git index -> write_changes -> format_result
```

Design points:

- **Locks before reading.** A real run locks every file in the glob, then reads once.
- **Synchronous work inside the async tool**, like `edit_file`, so no other file tool runs
  in between.
- **Any refusal from `require_access` blocks the real run.** Hidden files are already left
  out of the file list, so no extra hidden/read-only distinction.
- **Index read before the first write**, so a git error leaves everything untouched.

Choices the issue leaves open:

- A file without write permission on disk counts as read-only.
- A read-only file with matches refuses the real run, also if its content would not change.
- Without a git repository the reply says so once instead of marking every file.
- The old mode is set on the temp file before the swap, so a file never has other
  permissions than before.

## Files

| File | Change | Step |
|---|---|---|
| `src/mcp_workspace/file_tools/replace.py` | new | 1–3 |
| `tests/file_tools/test_replace.py` | new: matching | 1 |
| `tests/file_tools/test_replace_preview.py` | new: preview | 2 |
| `tests/file_tools/test_replace_write.py` | new: real run | 3 |
| `src/mcp_workspace/file_tools/byte_writer.py` | optional `mode` | 3 |
| `tests/file_tools/test_byte_writer.py` | mode behaviour | 3 |
| `src/mcp_workspace/git_operations/checkout_render.py` | module docstring only | 3 |
| `src/mcp_workspace/toolset/write.py` | register the tool | 4 |
| `tests/toolset/test_replace_in_files.py` | new | 4 |
| `tests/toolset/tool_schemas/replace_in_files.json` | new | 4 |
| `tests/toolset/test_toolset.py` | add tool | 4 |
| `tests/test_file_access_tools.py` | access-rule cases for the tool | 4 |
| `tests/test_tool_descriptions.py` | add tool | 4 |
| `tests/test_path_separator_invariant.py` | add tool | 4 |
| `README.md`, `SECURITY.md`, `.claude/CLAUDE.md` | document | 5 |
| `docs/LIBRARY_USE.md`, `docs/ARCHITECTURE.md`, `docs/release-notes.md` | document | 5 |
| `tests/LLM_Test.md` | new test case | 5 |

No new folders. All files stay within 750 lines.
