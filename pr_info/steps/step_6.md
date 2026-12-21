# Step 6 — `output="files"` in the search engine

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step
(`pr_info/steps/step_6.md`) test-first: write the tests, see them fail,
implement, and make all checks pass. One commit.

## WHERE

- `src/mcp_workspace/file_tools/search.py` (`search_paths`, `search_files`, `_content_result`)
- `src/mcp_workspace/file_tools/search_limits.py` (`build_hints`, `summarize`)
- `tests/file_tools/test_search_paths_hints.py`

## WHAT

```python
SearchOutput = Literal["matches", "files"]   # in search_limits.py

def search_paths(files, read_lines, glob=None, pattern=None, context_lines=0,
                 max_results=50, max_result_lines=200,
                 output: SearchOutput = "matches") -> dict[str, Any]
def search_files(project_dir, glob=None, pattern=None, context_lines=0,
                 max_results=50, max_result_lines=200,
                 output: SearchOutput = "matches") -> dict[str, Any]

# search_limits.py: new keyword parameter `output: SearchOutput`
def build_hints(*, output, ...) -> list[str]
def summarize(counts, *, output, ...) -> dict[str, Any]
```

## HOW

- `search_files` passes `output` to `search_paths`; the glob-only branch ignores it.
- `_content_result(scan, ..., output)`: with `output == "files"` it builds the
  files result and ignores `scan.matches` and `scan.cut_by`. Their budgets don't
  apply in this mode.
- `build_hints(output="files")`: no `output="files"` hint, no `context_lines`
  hint. The `max_results=` hint says "returns more results" for both modes.
- Fallback hint `FALLBACK_HINT = "a more specific pattern narrows the result"`:
  `build_hints` appends it when its list would otherwise be empty, and
  `drop_limit_hints` returns `[FALLBACK_HINT]` when removing the limit hints
  leaves nothing. That is the only place the fallback is added after fitting.
- `summarize(output="files")`: omits `matched_files` and `total_files` (the
  files result already carries `total_files`).
- Folder counts in files mode are file counts: the files branch converts the
  per-file match counts with `file_counts = {p: 1 for p in scan.counts}` and
  passes `file_counts` to `summarize`, never `scan.counts`.
- Update the docstrings of `search_paths` / `search_files`: `output`, the summary
  keys and the size limit.

## ALGORITHM

Files branch of `_content_result`:
```
paths = list(scan.counts)                                   # file order
file_counts = {p: 1 for p in scan.counts}                   # folders count files, not matches
result = {"mode": "content_search", "files": paths[:max_results], "total_files": len(paths),
          "total_matches": scan.total, "truncated": len(paths) > max_results} + note/glob_note + skipped
cut_by = "max_results" if result["truncated"] else ("size" if result_size(result) > LIMIT else None)
if cut_by: truncated = True; result.update(summarize(file_counts, output="files", cut_by=cut_by, ...))
if cut_by and fit_prefix(result, "files", LIMIT): result["hints"] = drop_limit_hints(result["hints"])
```
## DATA

`{"mode": "content_search", "files": [str], "total_files": int, "total_matches": int,
"truncated": bool}` plus `folders` / `hints` when truncated.

## Tests (`tests/file_tools/test_search_paths_hints.py`)

- `output="files"`, small search → paths in file order, `total_files`,
  `total_matches`, no `details` / `matched_files`.
- `output="files"`, cut by `max_results` → `folders`, a `max_results=` hint, no
  `output="files"` hint, no `matched_files`.
- `output="files"`, cut by `max_results`, files with several matches each
  (e.g. `a/1.py`, `a/2.py` with 5 hits each, `b/1.py` with 1 hit) → folder
  counts are file counts: `a/` = 2, `b/` = 1.
- `output="files"`, 2,000 matching files with long paths, `max_results=5000` →
  `result_size <= 30_000`, no `max_results=` hint, hints non-empty.
- `output="files"`, 2,000 files flat in one folder, `max_results=5000`, size
  cut → the fallback hint is the only one.
- `output="files"` with `context_lines=50` and `max_result_lines=1` → same
  result as with the defaults.
- `output="files"` with glob only → identical to `output="matches"` (`file_search`).
