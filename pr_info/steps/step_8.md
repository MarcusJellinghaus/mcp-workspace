# Step 8 — Phase 1: `read_sources`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 8 only** from
> `pr_info/steps/step_8.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`) and mypy through the MCP tools; all must pass. One commit.

## WHERE

- New: `src/mcp_workspace/toolset/_reference_copy_source.py`
- `src/mcp_workspace/toolset/reference.py`: rename `_notes` → `reference_notes` (update
  its three callers in `_run_reference_read`).
- New: `tests/toolset/test_reference_copy_source.py`. Tests that build git repos are
  `@pytest.mark.git_integration`; mock `fetch_origin` as `test_reference_freshness.py`
  does.

## WHAT

```python
@dataclass(frozen=True)
class SourceItem:
    data: bytes | None = None
    mode: str | None = None    # None for folder reads
    blob: str | None = None    # None for folder reads
    refused: str | None = None # per-item refusal reason (missing, symlink, submodule, dir, access)
    failed: str | None = None  # per-item failure (git / OS error)

@dataclass(frozen=True)
class SourceBatch:
    ref: str                   # label, e.g. "origin/main" or "local folder"
    commit: str | None         # full sha; None for folder reads
    notes: list[str]           # fetch-failure / fallback notes
    alternates: str | None     # f"{snap.common_dir}/objects"; None for folder reads
    object_format: str | None
    items: list[SourceItem]    # same order as `sources`

def read_sources(
    ctx: WorkspaceContext, name: str, path: Path, sources: list[str], ref: str | None
) -> SourceBatch:
    """Sync; run in a worker thread with no locks held. Raises ValueError for
    whole-call errors (ref unresolved / option-like, ref on a non-git folder)."""
```

## HOW

- Lazy import of `ref_snapshot` (`open_ref_snapshot`, `RefSnapshot`, `RefFallback`,
  `RefNotFoundError`, `NotAFileError`) inside `read_sources`.
- Notes: `reference_notes(ctx, name, snap.where | None, no_default=...)` from
  `toolset/reference.py`.
- Snapshot item: `rel = ref_relative_path(src, path)`, then `snap.read_entry(rel, src)`.
  - `ValueError` from `ref_relative_path`, `FileNotFoundError`, `IsADirectoryError` and
    `NotAFileError` → `refused=str(exc)`;
  - any other `ValueError` (git error) → `failed=str(exc)`.
- Folder item:
  - `abs_path, _ = normalize_path(src, path)`, then
    `require_access(src, path, FileAccess.READ_ONLY, reference=True)` → refused on
    `ValueError`;
  - `abs_path.is_symlink()` → refused "source is a symlink";
  - a directory → refused;
  - otherwise `abs_path.read_bytes()`; an `OSError` → failed.
- Whole-call errors carry the notes via `with_notes` (as `_run_reference_read` does).
- With auto-fetch off, the unresolved-ref error says so:
  `"...; auto-fetch is off (reference_fetch_interval_minutes=0)"`.

## ALGORITHM

```
fetch_if_stale(ctx, name, path)
for attempt in (0, 1):
    try: with open_ref_snapshot(path, name, ref) as snap:
        if RefSnapshot: return batch(snap.ref, snap.sha, notes, f"{snap.common_dir}/objects", snap.object_format, [entry(s) for s in sources])
        if ref is not None: raise ValueError(f"ref given, but reference '{name}' is not a git repository")
        return batch("local folder", None, notes(no_default=snap is NO_DEFAULT), None, None, [folder(s) for s in sources])
    except RefNotFoundError: if attempt or interval == 0: raise (with the auto-fetch-off suffix when interval == 0)
    fetch_if_stale(ctx, name, path, force=True)
```

## DATA

`SourceBatch` / `SourceItem` as above. Exactly one of `data`, `refused` or `failed` is
set per item.

## Tests

- A git reference with `origin`: two files (`100755`, `100644`) → modes and blob ids
  set; `commit` is the full SHA; `alternates` ends in `objects`.
- One missing, one symlink (`120000` via `--cacheinfo`) and one valid source → refused,
  refused, data; the batch isn't aborted.
- `ref` unresolved → `fetch_origin` is called once more (force), then `ValueError`. With
  interval 0 → no fetch, and the message says auto-fetch is off.
- A `ref` that appears after the forced fetch: the mocked `fetch_origin` creates the
  tag only on its second call (the first call, from the plain `fetch_if_stale`, does
  nothing). Assert that the ref resolved, that `fetch_origin` was called exactly
  twice, and that the tag didn't exist before the second call, so the forced fetch
  is the one that made the ref resolve.
- A plain folder → `commit` None, raw bytes kept (CRLF), and a gitignored file is
  refused. A real symlink source is refused (skip where symlinks can't be created).
  `ref` with a plain folder → `ValueError`.
- `option-like` `ref` → `ValueError`.
