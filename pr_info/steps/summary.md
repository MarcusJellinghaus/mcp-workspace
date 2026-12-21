# Summary — #515 search_files: overview with narrowing hints instead of an oversized result

## Goal

No `search_files` / `search_reference_files` result exceeds 30,000 characters of
`indent=2` JSON, whatever the parameters. A truncated content search returns the
matches that fit plus a summary with concrete narrowing hints. A new
`output="files"` mode answers "which files mention X" cheaply. `warning` and
`freshness` are added outside the engine and stay exempt.

## Architectural / design changes

- **New module `file_tools/search_limits.py`**: pure helpers for size and
  summary. It has no search, file or glob logic. `search.py` keeps scanning and
  glob matching, and calls into it. No import cycle: `search_limits` never
  imports `search`.
- **One fitting primitive**, `fit_prefix(result, key, limit)`: a binary search for
  the longest leading slice of `result[key]` that keeps the whole result within
  `limit`. It is used for `details`, both `files` lists and the summary lists.
  Because the result only grows as entries are added, this is exactly "the first
  entries in file order, stopping at the first that does not fit". The existing
  behaviour stays.
- **Size measure**: `result_size(d) = len(json.dumps(d, indent=2))`. With default
  ASCII escaping, it is never shorter than FastMCP's
  `pydantic_core.to_json(indent=2)` text, so it is a safe upper bound. This is
  probed in step 2 and pinned end to end in step 7.
- **Split content search**: `_scan()` walks the files, counts matches per file
  (no line lists) and collects candidate matches. It records which limit cut the
  list first (`cut_by`: `"max_results"`, `"max_result_lines"` or `"size"`).
  `_content_result()` builds the response, adds the summary when the result is
  truncated or too large, and fits it.
- **Collection stops at the size limit**: the scan keeps a size tally per
  candidate of `len(context) + len(rel_path) + MATCH_OVERHEAD`, a lower bound of
  that entry's `indent=2` JSON (escaping only adds characters). It stops
  collecting once the tally exceeds 30,000 characters, and keeps counting.
  Because every entry costs at least `MATCH_OVERHEAD`, at most
  `RESULT_CHAR_LIMIT // MATCH_OVERHEAD` entries are collected, even for empty
  matching lines. This bounds memory and fitting cost when the parameters are
  raised. The `max_result_lines` budget still counts the match text only.
- **One-pass hints**: hints are built once, including the "raise
  `max_results` / `max_result_lines`" hint when that parameter caused the cut. If
  fitting then drops any candidate, that hint is removed. Removing it only
  shrinks the result.
- **Glob hint checked against the listing**: one rule,
  `/<escaped folder>/**/<last segment of the caller's glob, or *>`. It is kept
  only if `_match_glob(candidate, files)` gives exactly the caller's glob matches
  inside that folder. Otherwise the hint is left out.
- **`output: Literal["matches", "files"] = "matches"`** runs from both tools down
  to `search_paths`.

## Result shapes

Content search, `output="matches"` (summary keys only when `truncated`):

```python
{
    "mode": "content_search",
    "details": [{"file": str, "line": int, "text": str}, ...],  # unchanged shape
    "total_matches": int,
    "truncated": bool,
    # only when truncated:
    "total_files": int,                                  # files with >= 1 match
    "matched_files": [{"file": str, "count": int}, ...], # top 20, stable sort by count desc
    "folders": [{"folder": str, "count": int}, ...],     # top 10, folder ends with "/"
    "hints": [str, ...],
    # unchanged optional keys: "note", "glob_note"
    # when any file was skipped:
    "skipped_files": [str, ...],                         # first 20
    "total_skipped_files": int,
}
```

Content search, `output="files"`: `mode` (`"content_search"`), `files` (paths
only, file order, capped by `max_results`), `total_files`, `total_matches` and
`truncated`. When truncated it adds `folders` and `hints`, not `matched_files`.
The same `skipped_files` / `note` / `glob_note` keys apply.

Glob-only (`file_search`): unchanged keys. When truncated, `files` is fitted to
the limit and `folders` is added (counts = files). No hints. `output` has no
effect.

### Folder counts

Find the common parent directory of the counted paths and group each path by
the first segment below it. Files directly in the common parent are not grouped.
Keep the top 10, stable-sorted by count, descending. `count` is matches in
content mode and files in `output="files"` and glob-only mode.

### Hints (fixed order, each pasteable)

1. `output="files" returns only the matching file paths`: unless `output="files"`.
2. `context_lines=0 shortens each match (now N)`: only if `output="matches"` and `context_lines > 0`.
3. `glob="<glob>" limits the search to <folder>`: when a correct glob can be built.
4. `max_results=<2N> returns more results (now N)` or `max_result_lines=<M> returns more match text (now N)`, with `M = max(2N, ceil(needed_chars / 120))` so the cut match fits: only when that parameter caused the cut and fitting dropped nothing.
5. Fallback, only if the list is otherwise empty: `a more specific pattern narrows the result`.

Limit-naming hints start with the parameter name (`max_results=`,
`max_result_lines=`), so they can be removed by prefix.

## Constants (`search_limits.py`)

| Name | Value |
|---|---|
| `RESULT_CHAR_LIMIT` | 30_000 |
| `SUMMARY_CHAR_LIMIT` | 6_000 |
| `TOP_FILES` | 20 |
| `TOP_FOLDERS` | 10 |
| `SKIPPED_LIMIT` | 20 |
| `MATCH_OVERHEAD` | 60 (≤ the JSON overhead of the smallest `details` entry) |

## Decisions taken in planning (open questions, defaults applied)

- The summary keys are top level next to `details`, not nested.
- `total_skipped_files` is present whenever `skipped_files` is.
- Glob-only adds `folders` whenever the result is truncated, whatever the cause.
- `output="files"`, cut by the size limit with all files in one flat folder, has
  no glob that can narrow further. The generic fallback hint (5) covers this.

## Files

Created:

- `src/mcp_workspace/file_tools/search_limits.py`
- `tests/file_tools/test_search_limits.py`: unit tests of the pure helpers in `search_limits.py` (`fit_prefix`, `folder_counts`, `summarize` cap)
- `tests/file_tools/test_search_paths_limits.py`: end-to-end `search_paths` limit and truncation tests (skipped files, glob-only, content summary, size limit)
- `tests/file_tools/test_search_paths_hints.py`: end-to-end `search_paths` glob hint and `output="files"` tests
- `tests/toolset/test_search_result_size.py`: end-to-end FastMCP text size

Modified:

- `src/mcp_workspace/file_tools/search.py`
- `src/mcp_workspace/toolset/read.py`
- `src/mcp_workspace/toolset/reference.py`
- `tests/file_tools/test_search.py`: the line-map assertion only (the file is near the 750-line limit; add nothing)
- `tests/file_tools/test_search_paths.py`: the line-map assertion
- `tests/test_reference_search_mcp_tools.py`: the exact-argument mock asserts
- `tests/test_reference_search_at_ref.py`: one `output="files"` test at the ref
- `tests/toolset/tool_schemas/search_files.json`, `tests/toolset/tool_schemas/search_reference_files.json`
- `docs/release-notes.md`

Not touched: `tach.toml` and `.importlinter` (both work at the `file_tools`
package level), and `mcp-tools-py`'s `library_search.py` (out of scope).

## Steps

1. `skipped_files` cap and the new module.
2. Size measure, `fit_prefix`, folder counts; glob-only size limit.
3. Content truncated summary (counts, top files, folders, hints) for the `max_results` / `max_result_lines` cuts.
4. Content size limit: collection stop, fitting, size-cause hints.
5. Glob narrowing hint.
6. `output="files"` in the engine.
7. Tool layer, descriptions, schema snapshots, end-to-end size test, release notes.
