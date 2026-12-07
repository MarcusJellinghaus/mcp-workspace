# Step 1 — Byte writer

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 1 only** from
> `pr_info/steps/step_1.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`) and mypy through the MCP tools; all must pass. One commit.

## WHERE

- New: `src/mcp_workspace/file_tools/byte_writer.py`
- New: `tests/file_tools/test_byte_writer.py`

## WHAT

```python
def supports_exec_bit() -> bool:
    """True where os.chmod can set the executable bit (POSIX), False on Windows."""

def write_bytes_atomically(abs_path: Path, data: bytes, executable: bool) -> None:
    """Write data to abs_path via a temp file in the same directory, creating parents.

    The temp file is created with mode 0o777 (executable) or 0o666 so the kernel
    applies the umask, as git checkout does. Raises OSError on failure.
    """

def set_executable(abs_path: Path, executable: bool) -> bool:
    """Set or clear the x bits derived from the existing r bits, without rewriting.

    Returns True if the mode changed; False when unchanged or on Windows (no-op).
    """
```

## HOW

- Stdlib only (`os`, `secrets`, `pathlib`). No `os.umask()`: it is process-wide.
- Not exported from `file_tools/__init__.py`. Callers import the module directly.
- Modelled on `_write_file_atomically` in `file_operations.py`, but for bytes, with no
  newline handling and an explicit mode. Don't change `_write_file_atomically`.

## ALGORITHM

```
write_bytes_atomically:
  abs_path.parent.mkdir(parents=True, exist_ok=True)
  tmp = parent / f".{name}.{secrets.token_hex(4)}.tmp"
  fd = os.open(tmp, O_CREAT|O_EXCL|O_WRONLY|getattr(os,"O_BINARY",0), 0o777 if executable else 0o666)
  write all of data to fd (os.fdopen(fd, "wb")); on Windows unlink abs_path if it exists
  os.replace(tmp, abs_path); finally: unlink tmp if it still exists
set_executable:
  if not supports_exec_bit(): return False
  st = os.stat(abs_path).st_mode; read = st & 0o444
  new = (st & ~0o111) | ((read >> 2) if executable else 0)
  if new == st: return False; os.chmod(abs_path, new); return True
```

## DATA

`write_bytes_atomically` returns `None` and raises `OSError` on failure.
`set_executable` returns a `bool`.

## Tests

- Bytes are written exactly: CRLF, lone CR, no trailing newline, NUL bytes, empty data.
- Missing parent directories are created. An existing file is replaced. No temp file is
  left behind after a forced failure (mock `os.replace` to raise `OSError`).
- POSIX only (`skipif(os.name == "nt")`):
  - with umask 022, the mode is `0o755` when executable and `0o644` otherwise; set the
    umask in the test and restore it after;
  - `set_executable` turns `0o640` into `0o750` and back; an unchanged mode returns
    False.
- Windows: `set_executable` returns False (mock `supports_exec_bit`, so the test runs
  on any OS).
