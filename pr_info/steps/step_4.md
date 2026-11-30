# Step 4 — `_chunk_paths` per-item overhead

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_4.md` only.
> TDD: write the tests first, then the code. Run `run_pylint_check`,
> `run_pytest_check` (`extra_args=["-n", "auto"]`) and `run_mypy_check`; all
> must pass. Run `run_format_code`. One commit for this step.

## WHERE

- `src/mcp_workspace/git_operations/core.py`
- `tests/git_operations/test_staging.py` (existing `_chunk_paths` unit tests)

## WHAT

```python
def _chunk_paths(
    paths: list[str], max_chars: int = 24000, overhead: int = 0
) -> list[list[str]]:
```

## HOW

Default `0` keeps every existing caller byte-identical. Docstring: `overhead` is
added per item, for arguments that each carry a fixed prefix argument
(e.g. `--cacheinfo `).

## ALGORITHM

```
added_len = len(path) + overhead + (1 if current else 0)
on chunk break: added_len = len(path) + overhead
(rest unchanged)
```

## DATA

Unchanged return type.

## Tests (in the existing `_chunk_paths` test class)

- `test_overhead_counts_per_item`: `_chunk_paths(["aa", "bb", "cc"], max_chars=10, overhead=2)` → `[["aa", "bb"], ["cc"]]` (4 + 1 + 4 = 9 ≤ 10; adding 5 more exceeds).
- `test_zero_overhead_unchanged`: same input without `overhead` matches the current behaviour.
