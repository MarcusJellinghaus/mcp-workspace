# Step 4 — `fetch_if_stale(..., force=)`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 4 only** from
> `pr_info/steps/step_4.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`) and mypy through the MCP tools; all must pass. One commit.

## WHERE

- `src/mcp_workspace/toolset/_reference_freshness.py`
- `tests/toolset/test_reference_freshness.py` (add tests; reuse its `_Clock` fixture
  and the `fetch_origin` mock pattern)

## WHAT

```python
def fetch_if_stale(
    ctx: WorkspaceContext, name: str, path: Path, force: bool = False
) -> None:
    """... force=True skips the staleness throttle (still never fetches when
    auto-fetch is off, interval 0) ..."""
```

## HOW

Only the two `_is_stale` checks change. Everything else stays as it is: the lock, the
record and the never-raises contract.

## ALGORITHM

```
if interval == 0: return
if not force and not _is_stale(ctx, name): return
with lock:
    if not force and not _is_stale(ctx, name): return
    ... existing fetch + record ...
```

## DATA

No change: returns `None` and writes a `FetchRecord`.

## Tests

- `force=True` right after a fresh fetch → `fetch_origin` is called again and the
  record is updated.
- `force=True` with interval 0 → no fetch.
- The default (`force=False`) is unchanged: the existing tests pass.
