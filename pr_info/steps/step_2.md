# Step 2 — Size measure, `fit_prefix`, folder counts; glob-only size limit

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step
(`pr_info/steps/step_2.md`) test-first: write the tests, see them fail,
implement, and make all checks pass. One commit.

## Precondition

Before writing code, run a scratch probe
(`.scratch/test_probe_515_size.py`, deleted afterwards). It checks that
`len(json.dumps(d, indent=2)) >= len(pydantic_core.to_json(d, indent=2).decode())`
for dicts holding: plain ASCII, quotes and backslashes, control characters
(`\x00`, `\x1b`, `\x7f`), non-ASCII text (umlauts, CJK, emoji) and nested lists.
If any case is shorter with `json.dumps`, write one line to
`pr_info/.blocked.txt` and stop.

## WHERE

- `src/mcp_workspace/file_tools/search_limits.py`
- `src/mcp_workspace/file_tools/search.py` (`search_paths`, glob-only branch)
- New: `tests/file_tools/test_search_limits.py` (pure helper tests)
- `tests/file_tools/test_search_paths_limits.py` (end-to-end `search_paths` tests)
- `tests/file_tools/test_search_paths.py`: only if `test_file_search_max_results_truncates` needs `folders` taken into account (it should still pass unchanged)

## WHAT

```python
RESULT_CHAR_LIMIT = 30_000
TOP_FOLDERS = 10

def result_size(result: dict[str, Any]) -> int:
    """Characters of the indent=2 JSON of result; >= FastMCP's text copy."""

def fit_prefix(result: dict[str, Any], key: str, limit: int) -> bool:
    """Shorten result[key] to its longest prefix that keeps result within limit.

    Returns True if entries were dropped.
    """

def folder_counts(counts: dict[str, int]) -> list[dict[str, Any]]:
    """Top TOP_FOLDERS folders one level below the common parent of the paths."""
```

## HOW

Glob-only branch of `search_paths`, after building `file_result` and adding
`glob_note`:

```
if result_size(file_result) > RESULT_CHAR_LIMIT: file_result["truncated"] = True
if file_result["truncated"]:
    file_result["folders"] = folder_counts({p: 1 for p in matched})
    fit_prefix(file_result, "files", RESULT_CHAR_LIMIT)
```

## ALGORITHM

`fit_prefix`:
```
items = result[key]
if result_size(result) <= limit: return False
lo, hi = 0, len(items)            # invariant: items[:lo] fits
while lo < hi: mid = (lo+hi+1)//2; result[key] = items[:mid]; lo, hi = (mid, hi) if fits else (lo, mid-1)
result[key] = items[:lo]; return True
```

`folder_counts`:
```
parent = longest common prefix of [p.split("/")[:-1] for p in counts]
for path, n in counts.items():          # dict order = file order
    parts = path.split("/")
    if len(parts) > len(parent) + 1: acc["/".join(parts[:len(parent)+1]) + "/"] += n
return [{"folder": f, "count": c} for f, c in sorted(acc.items(), key=-count, stable)][:TOP_FOLDERS]
```

## DATA

- `folders`: `[{"folder": "src/pkg/", "count": 12}, ...]`, which may be `[]` (all files flat in one folder).
- Glob-only, truncated: `{"mode": "file_search", "files": [...fitting prefix], "total_files": int, "truncated": True, "folders": [...]}`.

## Tests

`tests/file_tools/test_search_paths_limits.py` (via `search_paths`):

- Large glob-only list: 2,000 files with ~80-character paths in several folders,
  `max_results=5000` → `result_size(result) <= 30_000`, `truncated`, `files` is a
  prefix of the input order, `total_files == 2000`, `folders` non-empty and
  sorted by count.
- Glob-only cut by `max_results` (small list) → `folders` present.
- Glob-only not truncated → no `folders` key.

`tests/file_tools/test_search_limits.py` (helpers called directly):

- Folder grouping below the common parent: paths under `src/a/...` and
  `src/b/...` give `src/a/` and `src/b/`, not `src/`; a flat list gives `[]`.
- `fit_prefix` with an escape-heavy list (`"\"\\"` strings): result within the
  limit, and one more entry would not fit.
