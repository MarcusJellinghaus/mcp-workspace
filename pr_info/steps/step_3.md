# Step 3 — Join overlapping search blocks

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_3.md` exactly: tests first, then the code. Change only the files listed in this step. One commit for the whole step.

## Goal

With `context_lines > 0`, blocks of the same file that overlap or touch are joined into one block that keeps every matching line number. `search_files` and `search_reference_files` both use `search_paths`, so one change covers both. `context_lines == 0` output does not change.

## WHERE

- `src/mcp_workspace/file_tools/search.py` (`_scan`, `_content_result`, docstrings of `search_paths` / `search_files`)
- `src/mcp_workspace/toolset/read.py` (`context_lines` description)
- `src/mcp_workspace/toolset/reference.py` (`context_lines` description)
- `docs/release-notes.md`

## WHAT

```python
def _cap_line(raw: str) -> str:
    """One line without its newline, cut at _MAX_LINE_CHARS with the existing note."""

def _trim_block(block: dict[str, Any], keep: int, context_lines: int) -> dict[str, Any]:
    """The joined block cut after its first `keep` matches."""
```

`_scan` keeps its signature. `_content_result` keeps its signature and reads `context_lines` it already receives.

## HOW

- Move the per-line cap in `_scan` into `_cap_line` (no change in output).
- `_scan` counts returned matches in a local `returned` counter; the `max_results` check uses it instead of `len(scan.matches)`.
- Per file, `_scan` tracks the last appended entry of that file and the exclusive end index of its window; reset at each new file.
- `_content_result`: after `fit_prefix(result, "details", RESULT_CHAR_LIMIT)` dropped entries, if the first dropped entry has `lines`, binary-search the largest `keep` (1 … len(lines) − 1) for which `details[:kept] + [_trim_block(block, keep, context_lines)]` fits `RESULT_CHAR_LIMIT`, and use it. Keep `drop_limit_hints` as today.
- `context_lines` description (both tools): "Lines of context around each match (0 = match line only). Blocks of one file that overlap or touch are joined; a joined block adds `lines` with every matching line number. No effect with output="files"."
- `search_paths` / `search_files` docstrings: one sentence with the same rule; `max_results` and `total_matches` count matches.
- Release notes: entry "Next minor release — search: join overlapping context blocks (#526)".

## ALGORITHM

In `_scan`, per match at index `i` (after counting it, and after the `cut_by` check):

```
start, end = max(0, i - c), min(n, i + c + 1)
if c > 0 and last is not None and start <= last_end:      # overlap or touch
    added = [_cap_line(l) for l in file_lines[last_end:end]]
    delta = "".join("\n" + a for a in added)               # "" when the match is already inside
    check returned >= max_results / size_used + len(delta) > RESULT_CHAR_LIMIT /
          chars_used + len(delta) > char_budget  → set cut_by (needed_chars = chars_used + len(delta)); continue
    last["text"] += delta; last.setdefault("lines", [last["line"]]).append(i + 1); last_end = end
    returned += 1; chars_used += len(delta); size_used += len(delta)
else:
    build and check the entry as today; on success append it,
    returned += 1, update chars_used / size_used as today, last, last_end = entry, end
```

`_trim_block(block, keep, c)`:

```
lines = block["lines"][:keep]
start = max(0, block["line"] - 1 - c)
text_lines = block["text"].split("\n")
end = min(start + len(text_lines), lines[-1] + c)          # exclusive, 0-based
out = {"file": block["file"], "line": block["line"], "text": "\n".join(text_lines[: end - start])}
if keep > 1: out["lines"] = lines
```

## DATA

- Single match (unchanged): `{"file": str, "line": int, "text": str}`.
- Joined block: `{"file": str, "line": int, "lines": [int, ...], "text": str}` — `line == lines[0]`, line numbers 1-based and ascending.
- `total_matches`, `matched_files` counts and `folders` counts unchanged (they count matches).

## TESTS

Write first, in the new `tests/file_tools/test_search_paths_join.py` (in-memory reader as in `test_search_paths.py`):

- `context_lines=0`, adjacent matches → one entry per match, no `lines` key
- `context_lines=1`, matches on lines 2 and 5 (windows 1–3 and 4–6 touch, no shared line) → one block, `line == 2`, `lines == [2, 5]`, text = lines 1–6 (covers the `start <= last_end` edge)
- `context_lines=1`, matches on lines 2 and 3 (overlap) → one block, shared lines once
- `context_lines=1`, matches on lines 2 and 6 (gap) → two entries, no `lines`
- matches in two files → never joined across files
- `max_results=2`, three touching matches → one block with `lines == [first, second]`, `truncated` true, `total_matches == 3`
- `max_result_lines` budget counts shared lines once: a joined block that fits only because shared lines are counted once is returned whole
- character-budget cut inside a block → the block is returned shortened (first matches kept), not dropped
- final size fit: a joined block too large for the 30,000-character result (long lines, many matches) → returned with fewer `lines`, not dropped; result size within `RESULT_CHAR_LIMIT`
- `_trim_block` unit cases: `keep=1` drops `lines`; block at file start (`start` clamped to 0)

Existing tests in `tests/file_tools/test_search_paths.py`, `test_search_paths_limits.py`, `test_search_paths_hints.py`, `test_search.py` and `tests/test_reference_projects_mcp_tools.py` must still pass; if one relied on one entry per overlapping match, update it to the joined shape.

Slow / integration tests: none.
