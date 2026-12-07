# Step 2 — `RefSnapshot.read_entry`, `common_dir`, `object_format`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 2 only** from
> `pr_info/steps/step_2.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`) and mypy through the MCP tools; all must pass. One commit.

## WHERE

- `src/mcp_workspace/git_operations/ref_snapshot.py`
- `src/mcp_workspace/git_operations/core.py` (`read_object_format`)
- New: `tests/git_operations/test_ref_snapshot_entry.py` (`@pytest.mark.git_integration`)

## WHAT

```python
# core.py
def read_object_format(repo: Repo) -> str:
    """Return "sha1" or "sha256" (rev-parse --show-object-format).

    Raises ValueError (naming git's stderr or the output) when rc != 0 or the
    output is anything else. No silent fallback: a wrong guess would hide a
    SHA-1/SHA-256 mismatch. Callers turn the ValueError into a whole-call error
    (open_checkout in step 5, read_sources in step 8).
    """

# ref_snapshot.py
class NotAFileError(ValueError):
    """The entry at the path is a symlink (120000) or a submodule (160000)."""

@dataclass(frozen=True)
class RefEntry:
    data: bytes   # blob content, unaltered
    mode: str     # "100644" or "100755"
    blob: str     # full blob id

class RefSnapshot:  # existing
    def read_entry(self, path: str, display_path: str | None = None) -> RefEntry: ...
    @property
    def common_dir(self) -> str: ...      # str(self.repo.common_dir)
    @cached_property
    def object_format(self) -> str: ...   # read_object_format(self.repo)
```

## HOW

- `read_entry` follows the structure of `read_bytes`: an empty path or a `Tree` raises
  `IsADirectoryError`; a missing entry raises the existing `_not_found(...)`
  (`FileNotFoundError`); a `Submodule`, or a `Blob` whose mode is `0o120000`, raises
  `NotAFileError`. The message names the kind, `self.where` and the reference, e.g.
  `"Path 'x' is a symlink (120000) in origin/main @ abc1234 of reference 'r'; not copied"`.
- Read the data with `_guarded(self.name, _blob_bytes, entry)`. Reading through the
  snapshot makes a partial clone fetch the blob.
- `mode = f"{entry.mode:o}"`, `blob = entry.hexsha`.
- `read_bytes` stays as it is; its callers' behaviour doesn't change.
- Document `NotAFileError` in the module docstring list of exception types callers see.

## ALGORITHM

```
if path == "": raise IsADirectoryError
entry = _guarded(name, _tree_entry, self.tree, path)
if entry is None: raise self._not_found(path, shown)
if Tree: raise IsADirectoryError
if Submodule or entry.mode == _SYMLINK_MODE: raise NotAFileError(...)
return RefEntry(_guarded(name, _blob_bytes, entry), f"{entry.mode:o}", entry.hexsha)
```

## DATA

`RefEntry` as above. `common_dir` and `object_format` are `str`.

## Tests

Use a synthetic repo with an `origin` remote. Copy the setup from the existing
`tests/git_operations/test_ref_snapshot.py`.
- A `100755` file → `mode == "100755"`, and `blob` equals `git rev-parse <sha>:<path>`.
  A `100644` file → `"100644"`. The data is byte-exact, CRLF included.
- A `120000` and a `160000` entry built with `git update-index --add --cacheinfo` plus a
  commit (no filesystem symlink) → `NotAFileError`, with "symlink" / "submodule" in the
  message.
- Missing → `FileNotFoundError`; directory and root → `IsADirectoryError`.
- `common_dir` is the repo's `.git` directory; `object_format == "sha1"`.
- `read_object_format` (unit tests, `run_git_raw` mocked):
  - rc 128 → `ValueError` carrying the stderr;
  - rc 0 with output that is neither `sha1` nor `sha256` (e.g. the echoed
    `--show-object-format`) → `ValueError`;
  - rc 0 with `sha256` → `"sha256"`.
