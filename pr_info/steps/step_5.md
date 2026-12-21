# Step 5 — Narrowing hint: a pasteable `glob` for the largest folder

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step
(`pr_info/steps/step_5.md`) test-first: write the tests, see them fail,
implement, and make all checks pass. One commit.

## WHERE

- `src/mcp_workspace/file_tools/search.py` (`_escape_glob`, `_glob_hint`, wiring)
- `src/mcp_workspace/file_tools/search_limits.py` (`build_hints`, `summarize`)
- New: `tests/file_tools/test_search_paths_hints.py`

## WHAT

```python
# search.py
def _escape_glob(path: str) -> str:
    """Backslash-escape wildmatch special characters in a literal path."""

def _glob_hint(files: list[str], matched: list[str], glob: str | None,
               folder: str) -> str | None:
    """A glob limiting the caller's search to folder, or None if none is exact."""

# search_limits.py: new keyword parameter
def summarize(counts, *, ..., glob_for: Callable[[str], str | None]) -> dict[str, Any]
def build_hints(*, ..., glob: str | None, folder: str | None) -> list[str]
```

## HOW

- `search_paths` passes
  `glob_for=functools.partial(_glob_hint, files, matched, glob)` through
  `_content_result` to `summarize`.
- `summarize` calls `glob_for(folders[0]["folder"])` when `folders` is
  non-empty, and passes the result to `build_hints`.
- `build_hints` inserts `f'glob="{g}" limits the search to {folder}'` as hint 3
  (after the `context_lines` hint, before the limit hints).
- The glob logic stays in `search.py` next to `_match_glob`; `search_limits`
  only receives a callable, so there is no import cycle.

## ALGORITHM

`_glob_hint`:
```
last = "*" if glob is None else (glob.rstrip("/").rsplit("/", 1)[-1] or "*")
if last == "**": last = "*"          # src/** -> /src/pkg/**/*, not /src/pkg/**/**
candidate = "/" + _escape_glob(folder.rstrip("/")) + "/**/" + last
expected = {p for p in matched if p.startswith(folder)}
try: actual = set(_match_glob(candidate, files))
except ValueError: return None
return candidate if actual == expected else None
```

`_escape_glob`: prefix each of `\ [ ] * ? ! #` with `\`. Confirm with a
scratch probe that pathspec's `GlobPattern` matches the escaped literal (e.g. a
folder `a[1]` or `x*y`). The same probe checks that, for caller glob `src/**`,
the candidate `/src/pkg/**/*` matches exactly the files under `src/pkg/` at
any depth. The check in `_glob_hint` drops a wrong glob anyway.

## DATA

The `hints` entry is, for example,
`glob="/src/pkg/**/*.py" limits the search to src/pkg/`.

## Tests (`tests/file_tools/test_search_paths_hints.py`, via `search_paths`, truncated with `max_results=1`)

- No caller glob → hint `glob="/<largest folder>/**/*"`; feeding it back into
  `search_paths` gives only files under that folder.
- Caller glob `*.py` → the candidate ends `/**/*.py`, and a `.txt` file in the
  folder is not matched.
- Caller glob `src/**` (the issue's example) → a hint for the folder below
  `src/`, ending `/**/*` (not `/**/**`), that matches files at any depth in it.
- Caller glob that cannot be narrowed by the rule (e.g. `src/*/x.py` with a
  deeper `x.py` present) → no glob hint; the `output="files"` hint is still
  present.
- Folder named `a[1]` → the hint is present and matches exactly that folder's files.
- All matches in one file → no glob hint.
