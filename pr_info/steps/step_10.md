# Step 10 — Phase 2, evaluation and dry run: `apply_items(dry_run=True)`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 10 only** from
> `pr_info/steps/step_10.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`) and mypy through the MCP tools; all must pass. One commit.

## WHERE

- `src/mcp_workspace/toolset/_reference_copy_run.py` (add `DestPlan`, `apply_items`,
  and the per-item evaluation `_evaluate`)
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

In this step `apply_items` supports `dry_run=True` only; `dry_run=False` raises
`NotImplementedError` (no caller yet — the tool arrives in step 12). Step 11 adds the
real run.

## HOW

- Lazy import: `from mcp_workspace.git_operations.checkout_render import open_checkout`.
- `with open_checkout(ctx.project_dir, batch.alternates) as repo:` — `repo is None`
  means a non-git workspace. Add the top-level note "workspace is not a git repository:
  raw bytes copied, no hash check, no staging".
- If both `batch.object_format` and `repo` are set and their formats differ →
  `ValueError` (whole call).
- `index = repo.read_index()` once. Filter drivers come from two batches: first the
  `.gitattributes` items, then the rest after those are processed (step 11 writes them
  in between in a real run). Only for items with a blob and a git workspace.
- Spelling: `git_rel = index[fold_path(rel)].path` if tracked. Otherwise the disk
  spelling: on Windows, case-fold match the name in `os.listdir(parent)`; else `rel`.
  Use `git_rel` for every git call.
- `_evaluate` per item (in `order`):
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
     - otherwise `R = data` and `round_trips = False`; for a folder read add the note
       "read from folder: copied as-is, no line-ending conversion, no blob id".
  5. Compare: `current = abs.read_bytes()` if it exists. An `OSError` from that read
     (e.g. `PermissionError`) → the item is `failed` with `f"cannot read destination:
     {exc}"` in `reason`; the other items continue. Otherwise
     `content_same = current == R or (round_trips and repo.hash_worktree(git_rel) == blob)`.
     In the hash case, note "line endings differ from what checkout would write".
  6. Mode: `disk_mode` from `os.stat` on POSIX only ("100755" if any x bit, else
     "100644"). `current_mode = destination_mode(...)`. When it is None, the destination
     exists and the source has a mode, note "untracked, mode unknown".
     `mode_settable = repo is None or supports_exec_bit() or not repo.file_mode`.
  7. Build the `DestState` and call `decide()` (step 9).
  8. Dry run: for `would_overwrite` with a current file, take `diff` and line-ending
     notes from `describe_difference(R, current, rel)` (step 7).
  9. Mode difference (real run and dry run): when `current_mode` and `source_mode` are
     both known and differ, append `f"mode {current_mode} → {source_mode}"` to the
     item's `notes`. `reason` is always `decide()`'s reason, unchanged, so e.g. the
     exact `read-only — a real copy would be refused` is kept.
- If the batch contains a `.gitattributes` destination and `dry_run`, add the
  top-level note "this batch changes .gitattributes; items were rendered with the
  attributes on disk".
- Any `ValueError` from `render` or a hash call → that item is `failed` with the message
  in `reason`; the rest continue.
- After the loop: `cap_diffs(items, ctx.read_max_lines)`.

## ALGORITHM

```
if not dry_run: raise NotImplementedError
with open_checkout(...) as repo: check formats; index = read_index()
for i in order: item[i] = to_dict(_evaluate(i))   # .gitattributes first, filters batched per group
cap_diffs(items, ctx.read_max_lines)
return items, notes
```

## DATA

Item dict keys:
`source, destination, outcome, reason, blob, mode, staged, warnings, notes`, plus
`diff` only when `dry_run`. `blob` and `mode` are the source's (None for folder reads).
`staged` is `None` in a dry run.

## Tests

- An LF `.bat` blob with `*.bat text eol=crlf` in the workspace, missing destination →
  `would_create`. A destination already holding the CRLF bytes → `identical` with no
  line-ending note.
- An LF file on disk at that path, tracked → `identical` with the "line endings differ"
  note.
- A non-round-trippable blob (CRLF blob at a `text eol=lf` path) → the round-trip
  warning; identity is decided on rendered bytes.
- A directory destination → refused. A `filter=lfs` destination → refused. A conflict
  entry → refused.
- An unreadable destination (monkeypatch `Path.read_bytes` to raise `PermissionError`
  for that one path) → `failed` with `cannot read destination` in `reason`; the other
  items in the call still get their outcomes.
- Dry run: no file, no index change, no new objects in `ws/.git/objects`; a
  `would_create` and a `would_overwrite` item with a diff; a `.gitattributes` item adds
  the top-level note.
- A read-only (`writable=False` in the plan), tracked destination whose content and
  index mode both differ from the source (`100644` → `100755`), dry run →
  `would_overwrite`, `reason == "read-only — a real copy would be refused"` exactly,
  `notes` contains `mode 100644 → 100755`, and `diff` is set.
- `cap_diffs` is applied: with `read_max_lines` small, a later item carries the
  `diff truncated` warning.
- Object format mismatch (`dataclasses.replace` the batch's `object_format` to
  `sha256`) → `ValueError`.
- `dry_run=False` → `NotImplementedError`.
