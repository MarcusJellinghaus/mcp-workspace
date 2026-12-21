# Step 3 — Content search: summary for the `max_results` / `max_result_lines` cuts

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step
(`pr_info/steps/step_3.md`) test-first: write the tests, see them fail,
implement, and make all checks pass. One commit.

## WHERE

- `src/mcp_workspace/file_tools/search_limits.py`
- `src/mcp_workspace/file_tools/search.py`
- `tests/file_tools/test_search_limits.py` (summary cap)
- `tests/file_tools/test_search_paths_limits.py`
- `tests/file_tools/test_search_paths.py` (`test_max_results_truncation`)
- `tests/file_tools/test_search.py` (`test_files_key_present_when_truncated`: `lines` → `count`; add no tests to this file)

## WHAT

```python
# search_limits.py
SUMMARY_CHAR_LIMIT = 6_000
TOP_FILES = 20
CutBy = Literal["max_results", "max_result_lines", "size"]

def top_files(counts: dict[str, int]) -> list[dict[str, Any]]:
    """Top TOP_FILES files as {"file", "count"}, stable sort by count desc."""

def build_hints(*, context_lines: int, cut_by: CutBy,
                max_results: int, max_result_lines: int) -> list[str]:
    """Narrowing hints in the fixed order of summary.md."""

def summarize(counts: dict[str, int], *, context_lines: int, cut_by: CutBy,
              max_results: int, max_result_lines: int) -> dict[str, Any]:
    """total_files, matched_files, folders and hints; capped at SUMMARY_CHAR_LIMIT."""

# search.py
@dataclass
class _Scan:
    matches: list[dict[str, Any]]
    counts: dict[str, int]      # matches per file, file order
    total: int
    cut_by: CutBy | None
    skipped: list[str]

def _scan(files, compiled, read_lines, context_lines, max_results, max_result_lines) -> _Scan
def _content_result(scan: _Scan, *, context_lines, max_results, max_result_lines) -> dict[str, Any]
```

`_search_content` is replaced by `_scan` + `_content_result`; `search_paths`
calls both. The `output`, size and glob parameters are added in later steps.

## HOW

- `_scan` is today's loop, with `files_map` (line lists) replaced by
  `counts[rel_path] += 1`. At the first cut it sets `cut_by` to
  `"max_results"` (checked first) or `"max_result_lines"`. The cut logic is
  otherwise unchanged.
- `_content_result` builds `mode` / `details` / `total_matches` / `truncated`;
  if truncated, `result.update(summarize(...))`; then
  `result.update(cap_skipped(scan.skipped))`.
- `search_paths` adds `note` / `glob_note` as today.
- Glob hint (step 5) and `output` (step 6) are not part of this step; the
  `output="files"` hint is always emitted here.

## ALGORITHM

`build_hints`:
```
hints = ['output="files" returns only the matching file paths']
if context_lines > 0: hints.append(f"context_lines=0 shortens each match (now {context_lines})")
if cut_by == "max_results": hints.append(f"max_results={2*max_results} returns more results (now {max_results})")
if cut_by == "max_result_lines": hints.append(f"max_result_lines={2*max_result_lines} returns more match text (now {max_result_lines})")
return hints
```

`summarize`:
```
summary = {"total_files": len(counts), "matched_files": top_files(counts),
           "folders": folder_counts(counts), "hints": build_hints(...)}
fit_prefix(summary, "matched_files", SUMMARY_CHAR_LIMIT)
fit_prefix(summary, "folders", SUMMARY_CHAR_LIMIT)
return summary
```

## DATA

See "Result shapes" in `summary.md`. `matched_files` entries are
`{"file": str, "count": int}`; line numbers are gone.

## Tests

- `test_search_paths_limits.py` (via `search_paths`):
  - One file with very many hits (5,000 lines matching, defaults) →
    `matched_files == [{"file": ..., "count": 5000}]`, `total_files == 1`,
    `hints` names `max_results=100`.
  - Many matching files (100 files, different hit counts, defaults) →
    `matched_files` has 20 entries sorted by count desc, ties in file order,
    `total_files == 100`, `folders` ≤ 10 entries.
  - `max_result_lines=1` cut → the `max_result_lines=2` hint; with
    `context_lines=2` → the `context_lines=0` hint too; order as in summary.md.
  - First match larger than the `max_result_lines` budget → `details == []`
    and the `max_result_lines=` hint present.
  - Not truncated → no `total_files` / `matched_files` / `folders` / `hints`.
- `test_search_limits.py` (`summarize` called directly):
  - Summary cap: 30 files with 400-character paths → the summary keys
    together are ≤ 6,000 characters (`result_size` of the summary dict).
- `test_search_paths.py::test_max_results_truncation`:
  `matched_files == [{"file": "a.txt", "count": 5}]`, `total_files == 1`.
- `test_search.py::test_files_key_present_when_truncated`: `files_entry["count"] == 50`.
- `tests/test_reference_search_at_ref.py::test_content_truncation_in_ls_tree_order`
  must pass unchanged (equal counts keep the order).
