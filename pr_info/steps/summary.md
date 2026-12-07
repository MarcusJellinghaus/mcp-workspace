# Summary — `copy_reference_files` (#462)

New tool `copy_reference_files(reference_name, files, dry_run=False, overwrite=False, ref=None)`.
It copies files from a reference project into the workspace exactly as `git checkout`
would write them, applies and stages the executable bit, and in `dry_run` reports a
diff instead of writing. The issue (#462) is the specification. This file covers the
design and the file list; each `step_N.md` is one commit.

## Architectural / design changes

### Two phases

```
toolset/reference_copy.py  copy_reference_files (async, group workspace.reference, read_only=False)
  validate files (pydantic TypeAdapter), plan destinations (no git):
    normalize_path, check_readable / check_writable, duplicates (folded),
    inside-a-reference-folder refusal, processing order (.gitattributes first)
  phase 1  asyncio.to_thread(read_sources)        no locks
           toolset/_reference_copy_source.py
             fetch_if_stale → open_ref_snapshot(ref) → RefSnapshot.read_entry per item
             unresolved ref → fetch_if_stale(force=True) → reopen once → error
             folder read: normalize_path + require_access(reference=True), raw bytes
  phase 2  real run: file_locks (deduped, sorted) → git_write_lock; dry_run: no locks
           asyncio.to_thread(apply_items)
           toolset/_reference_copy_run.py
             open_checkout(project_dir, alternates) → CheckoutRepo | None (non-git)
             per item: render R → compare → decide() → write / chmod / stage
             one confirming index read for staged items
           toolset/_reference_copy_diff.py   dry_run diff text + cap across items
```

### Design decisions

- **R = the bytes a checkout writes.** For a blob source in a git workspace, R comes from
  `cat-file --filters --path=<dest>`, which reads the reference's objects through
  `GIT_ALTERNATE_OBJECT_DIRECTORIES`. For a folder-read source, or a non-git workspace,
  R is the raw bytes, compared byte for byte, with no filter check, no hash and no
  staging. Both cases share one code path: "R plus optional round-trip info".
- **Compare bytes first.** Destination bytes equal to R mean the content is the same.
  Only when the bytes differ and the blob round-trips (`hash-object --path` of R equals
  the blob id) is the destination hashed (`hash-object -- <dest>`). An equal hash gives
  `identical`, with a note that the line endings differ from what checkout would write.
  This is equivalent to the issue's identity definition, with fewer git calls.
- **One full index read** (`ls-files -s -z`, no pathspec, parsed by the existing
  `parse_ls_files_u_z`). It is keyed by folded path (`fold_path`, case-folded on Windows; `path_utils._folded`
  calls it too, so there is one folding rule), so case
  variants map to the index spelling without pathspec tricks. It also gives tracked
  status, index mode and conflict stages. A second read after staging confirms `staged`.
- **The outcome decision is a pure function** (`decide()` plus `destination_mode()`)
  with table-driven unit tests. Git and disk I/O stay in `apply_items`. A tracked
  destination's mode is its Destination-mode value only (index mode under
  `core.fileMode=false`); a mode change Windows can't apply (`core.fileMode=true`) is
  `refused`, never `mode_set`.
- **`read_object_format` never guesses:** rc != 0 or unknown output → `ValueError`, a
  whole-call error.
- **Forced fetch** is a `force=` flag on the existing `fetch_if_stale`: one code path,
  the same lock and fetch record.
- **No helper moves.** `_create_diff` becomes `create_diff` and `_is_binary` becomes
  `is_binary`, made public where they are. `toolset/reference.py::_notes` becomes
  public `reference_notes`. `is_binary` is imported inside the function that uses it,
  so building the tools never imports GitPython.
- **Layering** (`.importlinter` / `tach.toml`): git calls live in `git_operations`
  (`ref_snapshot.py`, new `checkout_render.py`). The byte writer lives in `file_tools`.
  The toolset modules import `git_operations` only inside functions. `fold_path` goes
  in `utils/git_paths.py`, so both layers can use it.
- **`dry_run` for a missing destination:** `would_create`, with no diff, since there is
  no destination file to diff against. "The batch changes `.gitattributes`" is a
  top-level note.

### Result shape

```python
{"ref": str, "commit": str | None, "notes": list[str],
 "items": [{"source", "destination", "outcome", "reason", "blob", "mode",
            "staged", "diff" (dry_run only), "warnings", "notes"}]}   # input order
```

## Files created / modified

### Created

| File | Content |
|---|---|
| `src/mcp_workspace/file_tools/byte_writer.py` | `write_bytes_atomically`, `set_executable`, `supports_exec_bit` |
| `src/mcp_workspace/git_operations/checkout_render.py` | `open_checkout`, `CheckoutRepo` (settings, index, filters, render, hash, stage) |
| `src/mcp_workspace/toolset/_reference_copy_source.py` | phase 1: `SourceItem`, `SourceBatch`, `read_sources` |
| `src/mcp_workspace/toolset/_reference_copy_run.py` | `DestState`, `Decision`, `destination_mode`, `decide`, `DestPlan`, `apply_items` |
| `src/mcp_workspace/toolset/_reference_copy_diff.py` | `describe_difference`, `cap_diffs` |
| `src/mcp_workspace/toolset/reference_copy.py` | the tool: `register`, `CopyItem` |
| `tests/file_tools/test_byte_writer.py` | |
| `tests/git_operations/test_ref_snapshot_entry.py` | |
| `tests/git_operations/test_ref_snapshot_ref.py` | |
| `tests/git_operations/test_checkout_render.py` | |
| `tests/git_operations/test_checkout_render_write.py` | |
| `tests/toolset/test_reference_copy_diff.py` | |
| `tests/toolset/test_reference_copy_source.py` | |
| `tests/toolset/test_reference_copy_decide.py` | |
| `tests/toolset/test_reference_copy_run.py` | |
| `tests/toolset/test_copy_reference_files.py` | acceptance tests |
| `tests/toolset/tool_schemas/copy_reference_files.json` | schema snapshot |

### Modified

| File | Change |
|---|---|
| `src/mcp_workspace/git_operations/ref_snapshot.py` | `RefEntry`, `NotAFileError`, `RefNotFoundError`, `read_entry`, `common_dir`, `object_format`, `open_ref_snapshot(..., ref=None)` |
| `src/mcp_workspace/git_operations/core.py` | `read_object_format(repo)` |
| `src/mcp_workspace/utils/git_paths.py` | `fold_path` |
| `src/mcp_workspace/file_tools/path_utils.py` | `_folded` calls `fold_path` |
| `src/mcp_workspace/toolset/_reference_freshness.py` | `fetch_if_stale(..., force=False)` |
| `src/mcp_workspace/toolset/reference.py` | `_notes` → `reference_notes`; module docstring; `usage` string |
| `src/mcp_workspace/file_tools/edit_file.py` | `_create_diff` → `create_diff` |
| `src/mcp_workspace/git_operations/conflicts.py` | `_is_binary` → `is_binary` |
| `src/mcp_workspace/toolset/__init__.py` | `reference_copy.register` in `_GROUPS` |
| `tests/toolset/test_toolset.py` | `EXPECTED`, `ASYNC_TOOLS` |
| `tests/test_tool_output_schema.py` | `DICT_RETURNING_TOOLS` |
| `tests/toolset/test_reference_freshness.py` | `force` tests |
| `README.md`, `SECURITY.md`, `docs/LIBRARY_USE.md`, `docs/reference-projects.md`, `docs/ARCHITECTURE.md`, `docs/release-notes.md`, `.claude/CLAUDE.md` | docs |

## Steps

1. Byte writer (`file_tools/byte_writer.py`)
2. `RefSnapshot.read_entry`, `common_dir`, `object_format`
3. `open_ref_snapshot(..., ref=)` resolution
4. `fetch_if_stale(..., force=)`
5. `checkout_render.py`: settings, index, filter attributes
6. `checkout_render.py`: render, hash, stage
7. Diff report (`create_diff` / `is_binary` made public)
8. Phase 1: `read_sources`
9. Pure decision: `destination_mode`, `decide`
10. Phase 2, evaluation and dry run: `apply_items(dry_run=True)` (spelling, filters,
    render/round trip, compare, diff and cap)
11. Phase 2, real run: write, chmod, stage, index confirmation
12. The tool, registration, acceptance tests
13. Docs
