# Step 11 — The tool `copy_reference_files`, registration, acceptance tests

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 11 only** from
> `pr_info/steps/step_11.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`), mypy and lint-imports / tach through the MCP tools; all must
> pass. One commit.

## WHERE

- New: `src/mcp_workspace/toolset/reference_copy.py`
- `src/mcp_workspace/toolset/__init__.py`: import `reference_copy`, add
  `reference_copy.register` to `_GROUPS` right after `reference.register`
- `tests/toolset/test_toolset.py`: `EXPECTED["copy_reference_files"] =
  ("workspace.reference", False)`, and add the tool to `ASYNC_TOOLS`
- `tests/test_tool_output_schema.py`: add `"copy_reference_files"` to
  `DICT_RETURNING_TOOLS`
- New: `tests/toolset/tool_schemas/copy_reference_files.json`: the tool's MCP
  `inputSchema` with `description` and `title` keys stripped recursively (as `_strip`
  in `tests/toolset/test_tool_schema_snapshot.py` does), in the same JSON layout as the
  existing files there (e.g. `read_reference_file.json`). There is no regeneration
  script: get the schema from `create_server(tmp_path).list_tools()` in a scratch
  probe, then delete the probe.
- New: `tests/toolset/test_copy_reference_files.py` (`@pytest.mark.git_integration`):
  the acceptance criteria, through `tool_specs(...)` with `reference_projects` pointing
  at a synthetic reference repo (with an `origin` bare repo). Mock `ensure_available` as
  the existing reference tests do.

## WHAT

```python
class CopyItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1, description="Path in the reference project")
    destination: str = Field(min_length=1, description="Workspace path to write")

_ITEMS = TypeAdapter(list[CopyItem])

def register(sink: ToolSink, ctx: WorkspaceContext) -> None:
    @log_function_call
    async def copy_reference_files(
        reference_name: Annotated[str, Field(description=...)],
        files: Annotated[list[CopyItem], Field(description=...)],
        dry_run: Annotated[bool, Field(description=...)] = False,
        overwrite: Annotated[bool, Field(description=...)] = False,
        ref: Annotated[str | None, Field(description=...)] = None,
    ) -> dict[str, Any]: ...
    sink.add(tool_spec(copy_reference_files, group="workspace.reference", read_only=False))

def _plan(ctx: WorkspaceContext, items: list[CopyItem], dry_run: bool) -> tuple[list[DestPlan], list[int]]: ...
def _inside_reference(ctx: WorkspaceContext, abs_path: Path) -> str | None: ...
```

## HOW

- `items = _ITEMS.validate_python([i.model_dump() if isinstance(i, BaseModel) else i
  for i in files])`, so plain dicts from library callers work. An empty list →
  `ValueError("files must not be empty")`.
- `path = await reference_project_path(ctx, reference_name)` (from `reference.py`;
  raises for an unknown reference).
- `_plan` (no git, no locks), per item:
  - `abs, rel = normalize_path(dest, ctx.project_dir)` → refused on `ValueError`;
  - `check_readable(ctx, dest)` → refused on `ValueError` (gitignored and not exposed:
    refused in both modes);
  - `writable` = `check_writable` passes;
  - duplicates: key `fold_path(rel)`; a later item is refused "duplicate destination
    (same file as item N)";
  - `_inside_reference`: for each configured reference whose `path.resolve()` is under
    `ctx.project_dir.resolve()`, refuse when `abs.resolve()` is under it ("destination
    is inside reference project 'X', which stays read-only").
  - `order` = indexes whose `PurePosixPath(rel).name == ".gitattributes"`, then the
    rest, each in input order.
- Phase 1: `batch = await asyncio.to_thread(read_sources, ctx, reference_name, path,
  [i.source for i in items], ref)`.
- Phase 2:
  - real run: keys = sorted set of `str((ctx.project_dir / rel).resolve())` for
    unrefused plans. Use an `AsyncExitStack`: enter
    `ctx.file_locks.setdefault(k, asyncio.Lock())` per key, then `ctx.git_write_lock`;
  - `dry_run`: no locks;
  - then `items, notes = await asyncio.to_thread(apply_items, ctx, batch, plans, order,
    overwrite=overwrite, dry_run=dry_run)`.
  - The fetch (phase 1) never runs under `git_write_lock`.
- Return `{"ref": batch.ref, "commit": batch.commit, "notes": batch.notes + notes,
  "items": items}`.
- Docstring: purpose; checkout semantics; outcomes enum; `dry_run` as the drift check;
  `ref` accepts branches, tags and SHAs in the reference clone; the result shape. Keep
  it concise; it becomes the schema snapshot.

## ALGORITHM

```
items = validate(files); if not items: raise
path = await reference_project_path(ctx, reference_name)
plans, order = _plan(ctx, items, dry_run)
batch = await to_thread(read_sources, ...)
async with (locks if not dry_run): result_items, notes = await to_thread(apply_items, ...)
return {"ref", "commit", "notes", "items"}
```

## DATA

The result dict per the summary. Items are in input order.

## Tests (acceptance criteria, one test each)

1. A `100755` `tools/reinstall_local.sh` → `hash-object --path` equals the source blob,
   staged `100755` (`core.fileMode=false`). Then `git_commit(paths=[...])` from
   `tool_specs` commits it as `100755` (`ls-tree HEAD`).
2. An LF `.bat` at `text eol=crlf` → CRLF on disk. A second dry run → `identical`, no
   line-ending note.
3. Several files from one call share one `commit`, and a refused item doesn't stop the
   rest.
4. A duplicate destination (`./x` and `x`) → the second is refused and the first is
   created.
5. Dry run: `identical`, `would_create`, and a changed file with a diff plus mode and
   line-ending information.
6. Dry run writes no file, no index entry and no object (compare file lists and
   `ls-files -s` before and after).
7. A read-only destination (`.mcp-file-access`) → refused in a real run; in a dry run,
   its outcome plus `read-only — a real copy would be refused`. A gitignored destination
   that isn't exposed → refused in both.
8. An existing tracked or untracked destination with different content → refused
   without `overwrite`; the dry run says `would_overwrite`.
9. A tracked destination differing only in mode → refused, then `mode_set` with
   `overwrite`; other items complete.
10. An untracked destination with identical content and a `100755` source → `mode_set`
    without `overwrite`.
11. A write error → `failed` for that item; the others complete.
12. Symlink and submodule sources, a missing source, a directory destination and a
    `filter=` destination → refused with clear messages.

Also: a destination inside a reference project under the workspace → refused; an empty
`files` list → `ValueError`; plain-dict `files` work when calling `spec.fn` directly.
