# Step 6 — `checkout_render.py`: render, hash, stage

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 6 only** from
> `pr_info/steps/step_6.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`) and mypy through the MCP tools; all must pass. One commit.

## WHERE

- `src/mcp_workspace/git_operations/checkout_render.py` (add methods to `CheckoutRepo`)
- New: `tests/git_operations/test_checkout_render_write.py` (`@pytest.mark.git_integration`)

## WHAT

```python
class CheckoutRepo:
    def render(self, blob: str, dest: str) -> bytes:
        """Bytes git checkout would write for blob at dest (cat-file --filters)."""
    def hash_bytes_at(self, data: bytes, dest: str) -> str:
        """Blob id of data as if added at dest (hash-object --path on a temp file
        outside the repo; writes no object)."""
    def hash_worktree(self, dest: str) -> str:
        """Blob id of the workspace file dest, with its attributes (no -w)."""
    def stage_mode(self, dest: str, executable: bool) -> tuple[bool, str]:
        """git add --chmod=±x -- dest. Returns (rc == 0, stderr); never raises."""
```

## HOW

- `render`: `run_git_raw(repo, "cat_file", "--filters", f"--path={dest}", blob,
  env={"GIT_ALTERNATE_OBJECT_DIRECTORIES": self.alternates} if self.alternates else None,
  strip_newline=False)`. rc != 0 → `ValueError(stderr)`.
- `hash_bytes_at`: `tempfile.mkstemp()` in the system temp directory (outside the
  repo), write the data, close, then `run_git_raw(repo, "hash_object", f"--path={dest}",
  "--", tmp, literal_paths=True)`. Always unlink the temp file. rc != 0 → `ValueError`.
- `hash_worktree`: `run_git_raw(repo, "hash_object", "--", dest, literal_paths=True)`.
  rc != 0 → `ValueError`.
- `stage_mode`: `run_git_raw(repo, "add", f"--chmod={'+x' if executable else '-x'}",
  "--", dest, literal_paths=True)`. Never `-f`, never `update-index`. The caller
  confirms the result with `read_index()`.
- `dest` is always the repo-relative forward-slash path in the index or disk spelling,
  chosen by the caller.

## ALGORITHM

```
render      → cat-file --filters --path=dest <blob>   (alternates env, keep trailing newline)
round trip  → hash_bytes_at(render(blob, dest), dest) == blob
identical   → bytes == R, else (round trip and hash_worktree(dest) == blob)
```

## DATA

`render` → `bytes`; `hash_*` → full hex id `str`; `stage_mode` → `(ok: bool, stderr: str)`.

## Tests

Use two repos: a reference repo with a commit, and a workspace repo with
`core.fileMode=false` and `open_checkout(ws, alternates=<ref>/.git/objects)`.
- An LF blob rendered at a path with `*.bat text eol=crlf` → CRLF bytes. At a path
  without attributes → unchanged. A trailing newline is kept.
- Round trip: an LF blob at `eol=crlf` → `hash_bytes_at(R) == blob`. A CRLF blob at a
  `text eol=lf` path → `hash_bytes_at(R) != blob` (non-round-trippable).
- `hash_worktree` of a CRLF file at an `eol=crlf` path equals the LF blob id.
- No objects written: snapshot the file list of `ws/.git/objects` before and after
  `render`, `hash_bytes_at` and `hash_worktree` → unchanged.
- `stage_mode(untracked.sh, True)` → `read_index()` shows `100755`. An ignored untracked
  path → `ok` False with stderr, and no index entry.
- `stage_mode` stderr carries the `core.safecrlf=warn` message for a non-round-trippable
  file (assert stderr is non-empty).
