# Step 3 — Pure parser for `git diff --raw -z`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_3.md` only.
> TDD: write the tests first, then the code. Run `run_pylint_check`,
> `run_pytest_check` (`extra_args=["-n", "auto"]`) and `run_mypy_check`; all
> must pass. Run `run_format_code`. One commit for this step.

## WHERE

- `src/mcp_workspace/git_operations/porcelain_parsers.py`
- `tests/git_operations/test_porcelain_parsers.py`

## WHAT

```python
class DiffRawEntry(NamedTuple):
    """One entry of ``git diff --raw -z --no-renames --no-abbrev``."""
    src_mode: str
    dst_mode: str
    dst_sha: str
    status: str   # single letter: A, M, T, D, U, ...
    path: str

def parse_diff_raw_z(output: bytes) -> list[DiffRawEntry]: ...
```

## HOW

Pure function next to the other parsers; no git, no imports beyond the module's
existing ones. Its caller arrives in step 5.

## ALGORITHM

```
fields = output.split(b"\0"); entries = []; i = 0
while i < len(fields):
    if not fields[i].startswith(b":"): i += 1; continue
    src_mode, dst_mode, _src_sha, dst_sha, status = fields[i][1:].split(b" ")
    entries.append(DiffRawEntry(decode..., status[:1], _decode(fields[i + 1]))); i += 2
```

The source SHA is skipped without inspection (a `U` entry carries HEAD's
non-zero blob SHA there).

## DATA

`list[DiffRawEntry]` in output order; empty output → `[]`.

## Tests (`class TestParseDiffRawZ`, unit — no git, no marker)

Build inputs as bytes, e.g. `b":100644 100755 " + sha1 + b" " + sha1 + b" M\0x.sh\0"`.

- empty output → `[]`
- `M` mode change → modes, `dst_sha`, status, path
- `T` (`100644 → 120000`)
- `A` with zero source (`000000 0{40}`), including the intent-to-add shape `000000 → 100644` with the empty-blob SHA
- `D` (zero destination)
- `U` with non-zero source SHA, destination `000000` and all-zero SHA
- several entries in one output keep order
- non-ASCII path (UTF-8 bytes) round-trips
