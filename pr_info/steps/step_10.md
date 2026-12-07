# Step 10 — Phase 2: `apply_items`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 10 only** from
> `pr_info/steps/step_10.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`) and mypy through the MCP tools; all must pass. One commit.

## WHERE

- `src/mcp_workspace/toolset/_reference_copy_run.py` (add `DestPlan`, `apply_items`)
- New: `tests/toolset/test_reference_copy_run.py` (`@pytest.mark.git_integration`;
  test repos set `core.fileMode=false` unless a test covers the `true` path). Call
  `apply_items` directly with a `SourceBatch` built by `read_sources` (step 8) and plans
  built by hand.

## WHAT

```python
@dataclass(frozen=True)
class DestPlan:
    source: str            # as given by the caller
    destination: str       # as given by the caller
    rel: str | None        # normalize_path result (posix); None when refused already
    writable: bool
    refused: str | None    # refusal decided before phase 2 (access, duplicate, inside a reference)

def apply_items(
    ctx: WorkspaceContext,
    batch: SourceBatch,
    plans: list[DestPlan],
    order: list[int],          # processing order: .gitattributes destinations first
    *, overwrite: bool, dry_run: bool,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Sync; run in a worker thread (real run: under the caller's locks).
    Returns (items in input order, extra top-level notes). Raises ValueError only
    for whole-call errors (object format mismatch, open_checkout errors)."""
```

## HOW

- Lazy import: `from mcp_workspace.git_operations.checkout_render import open_checkout`.
- `with open_checkout(ctx.project_dir, batch.alternates) as repo:` — `repo is None`
  means a non-git workspace. Add the top-level note "workspace is not a git repository:
  raw bytes copied, no hash check, no staging".
- If both `batch.object_format` and `repo` are set and their formats differ →
  `ValueError` (whole call).
- `index = repo.read_index()` once. Filter drivers come from two batches: first the
  `.gitattributes` items, then the rest after those are written (only for items with a
  blob and a git workspace).
- Spelling: `git_rel = index[fold_path(rel)].path` if tracked. Otherwise the disk
  spelling: on Windows, case-fold match the name in `os.listdir(parent)`; else `rel`.
  Use `git_rel` for every git call.
- Per item (in `order`):
  1. Skip if `plan.refused` or the source was refused/failed, copying that into the
     item.
  2. Refuse a destination that is a directory or a symlink (`os.path.islink` /
     `isdir`).
  3. Refuse a filter driver: `"filter=<driver> attribute: content would pass through
     the workspace's smudge filter"`.
  4. R:
     - blob and repo → `R = repo.render(blob, git_rel)`, and
       `round_trips = repo.hash_bytes_at(R, git_rel) == blob`; when False, warn "blob
       can't round-trip: git status will show this file modified after the copy";
     - otherwise `R = data`, and for a folder read add the note "read from folder:
       copied as-is, no line-ending conversion, no blob id".
  5. Compare: `current = abs.read_bytes()` if it exists. Then
     `content_same = current == R or (round_trips and repo.hash_worktree(git_rel) == blob)`.
     In the hash case, note "line endings differ from what checkout would write".
  6. Mode: `disk_mode` from `os.stat` on POSIX only ("100755" if any x bit, else
     "100644"). `current_mode = destination_mode(...)`. When it is None, the destination
     exists and the source has a mode, note "untracked, mode unknown".
  7. Build the `DestState` and call `decide()` (step 9).
  8. Real run:
     - `"write"` → `write_bytes_atomically(abs, R, executable=src_mode == "100755")`;
     - `"mode"` → `set_executable(abs, ...)` where supported;
     - then, if `stage_needed`, `repo.stage_mode(git_rel, ...)`. Put its stderr into
       `warnings`, plus "git add --chmod stages content as well as mode; replaced any
       partial staging of this path";
     - Windows with `file_mode` true and source `100755` → warning "mode 100755 not
       applied: this platform can't set the executable bit";
     - an `OSError` → outcome `failed` with the error in `reason`.
  9. Dry run: for `would_overwrite` with a current file, take `diff` and line-ending
     notes from `describe_difference(R, current, rel)` (step 7). Put a mode difference
     in `reason`.
  10. If the batch contains a `.gitattributes` destination and `dry_run`, add the
      top-level note "this batch changes .gitattributes; items were rendered with the
      attributes on disk".
- After the loop, if anything was staged: `index2 = repo.read_index()`, and set
  `staged = index2.get(fold(rel)).mode == source_mode` for those items. Then
  `cap_diffs(items, ctx.read_max_lines)` when `dry_run`.
- Any `ValueError` from `render` or a hash call → that item is `failed` with the message
  in `reason`; the rest continue.

## ALGORITHM

```
with open_checkout(...) as repo: check formats; index = read_index()
for i in order: item[i] = process(i)          # .gitattributes first, filters batched per group
if staged_any: index2 = read_index(); confirm staged
if dry_run: cap_diffs(items, ctx.read_max_lines)
return items, notes
```

## DATA

Item dict keys:
`source, destination, outcome, reason, blob, mode, staged, warnings, notes`, plus
`diff` only when `dry_run`. `blob` and `mode` are the source's (None for folder reads).
`staged` is `True`, `False` or `None` (no staging attempted).

## Tests

- A `100755` source into an untracked destination with `core.fileMode=false` →
  `created`, `staged` True, the index mode is `100755`, and `git hash-object --path`
  equals the blob.
- An LF `.bat` blob with `*.bat text eol=crlf` in the workspace → the file is written
  with CRLF. A second dry run → `identical` with no line-ending note.
- An LF file on disk at that path, tracked → `identical` with the "line endings differ"
  note.
- A `.gitattributes` item in the same batch is processed first, and later items are
  rendered with the new attributes (real run).
- A directory destination → refused. A `filter=lfs` destination → refused. A conflict
  entry → refused.
- A write error (mock `write_bytes_atomically` to raise `OSError`) → `failed`, and other
  items complete.
- Dry run: no file, no index change, no new objects in `ws/.git/objects`; a would_create
  and a would_overwrite item with a diff.
- Non-git workspace → raw bytes written, top-level note, `staged` None.
- Object format mismatch (monkeypatch the batch's `object_format` to `sha256`) →
  `ValueError`.
