# Step 1 — Cap `skipped_files` at 20 plus a total; create `search_limits.py`

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step
(`pr_info/steps/step_1.md`) test-first: write the tests, see them fail,
implement, and make all checks pass. One commit.

## WHERE

- New: `src/mcp_workspace/file_tools/search_limits.py`
- Modified: `src/mcp_workspace/file_tools/search.py` (`_search_content`)
- New: `tests/file_tools/test_search_paths_limits.py`

## WHAT

```python
# search_limits.py
"""Size limits and summary for search results."""

SKIPPED_LIMIT = 20

def cap_skipped(skipped: list[str]) -> dict[str, Any]:
    """Return the skipped-files keys: first SKIPPED_LIMIT paths plus the total.

    Returns {} when skipped is empty.
    """
```

## HOW

- `search.py` imports `cap_skipped` from `mcp_workspace.file_tools.search_limits`.
- In `_search_content`, replace `if skipped: result["skipped_files"] = skipped`
  with `result.update(cap_skipped(skipped))`.
- Update the docstrings of `_search_content` / `search_paths` / `search_files`
  for `skipped_files` (first 20) and `total_skipped_files`.

## ALGORITHM

```
if not skipped: return {}
return {"skipped_files": skipped[:SKIPPED_LIMIT], "total_skipped_files": len(skipped)}
```

## DATA

`{"skipped_files": list[str] (<= 20), "total_skipped_files": int}` or `{}`.
A capped `skipped_files` does not set `truncated`.

## Tests (`tests/file_tools/test_search_paths_limits.py`, via `search_paths` with an in-memory reader)

- 3,000 unreadable files (reader raises `OSError`) plus one readable match:
  `skipped_files` is the first 20 in file order, `total_skipped_files == 3000`,
  `truncated is False`.
- One unreadable file: `skipped_files == ["bad.py"]`, `total_skipped_files == 1`.
- No unreadable file: neither key is present.
