# Step 4 — Content search: 30,000-character size limit

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step
(`pr_info/steps/step_4.md`) test-first: write the tests, see them fail,
implement, and make all checks pass. One commit.

## WHERE

- `src/mcp_workspace/file_tools/search.py` (`_scan`, `_content_result`, `search_paths`)
- `src/mcp_workspace/file_tools/search_limits.py` (`MATCH_OVERHEAD`, `drop_limit_hints`)
- `tests/file_tools/test_search_limits.py` (`MATCH_OVERHEAD` lower bound)
- `tests/file_tools/test_search_paths_limits.py`

## WHAT

```python
# search_limits.py
# Fixed indent=2 JSON cost of one details entry beyond its text and path:
# braces, the "file"/"line"/"text" keys, quotes, indent, a 1-digit line number.
MATCH_OVERHEAD = 60

def drop_limit_hints(hints: list[str]) -> list[str]:
    """Remove the hints that name max_results / max_result_lines as liftable."""
```

`_content_result` gains the fitting; `note` / `glob_note` move into it (passed
as arguments) so they are counted before fitting.

## HOW

- `_scan`: check order is `max_results`, then size, then `max_result_lines`.
  A second tally `size_used` counts each candidate as `entry_size =
  len(context) + len(rel_path) + MATCH_OVERHEAD`, a lower bound of its JSON
  size. `chars_used` (text only) stays the `max_result_lines` budget. The size
  check `size_used + entry_size > RESULT_CHAR_LIMIT` → `cut_by = "size"` goes
  before the `max_result_lines` check. Because each entry costs at least
  `MATCH_OVERHEAD`, empty matching lines cannot make the scan collect up to
  `max_results` entries. A match too large for the
  result limit is then a size cut, not a `max_result_lines` cut, so no
  `max_result_lines=` hint is emitted for it: raising that parameter cannot
  help. Escaping only adds characters, so later matches could never fit;
  counting continues.
- `_content_result`: build the full result (details, totals, `note`,
  `glob_note`, capped skipped keys), then fit (see ALGORITHM).

## ALGORITHM

`_scan`, per candidate match (before appending):
```
entry_size = len(context) + len(rel_path) + MATCH_OVERHEAD
if len(matches) >= max_results: cut_by = "max_results"
elif size_used + entry_size > RESULT_CHAR_LIMIT: cut_by = "size"
elif chars_used + len(context) > max_result_lines * 120: cut_by = "max_result_lines"
else: append; chars_used += len(context); size_used += entry_size
```

`_content_result`:
```
result = base keys + note/glob_note + cap_skipped(scan.skipped)
cut_by = scan.cut_by or ("size" if result_size(result) > RESULT_CHAR_LIMIT else None)
if cut_by is None: return result
result["truncated"] = True; result.update(summarize(scan.counts, cut_by=cut_by, ...))
if fit_prefix(result, "details", RESULT_CHAR_LIMIT): result["hints"] = drop_limit_hints(result["hints"])
return result
```

`drop_limit_hints`: keep the hints that don't start with `max_results=` or `max_result_lines=`.

## DATA

The shape is unchanged from step 3. A size cut gives `truncated: True` with the
summary and no limit-naming hint.

## Tests (`tests/file_tools/test_search_paths_limits.py`, via `search_paths`)

Helper: `assert result_size(result) <= 30_000` in every test below.

- Large match set at default settings: 400 files × 3 matching 110-character
  lines → truncated; hints present; `details` a prefix of file order.
- Raised `max_result_lines=100_000`, `max_results=100_000` → within the limit;
  hints do not name `max_results=` / `max_result_lines=`.
- Large `context_lines=200` on long lines (defaults otherwise) → the first
  match does not fit: `details == []`, `context_lines=0` hint present, and no
  hint starts with `max_result_lines=`.
- Heavy JSON escaping: lines of `"\\\"\t\x01` repeated, plus non-ASCII text →
  within the limit, at least one match kept.
- Cut by `max_results` that also fits by size → `max_results=` hint kept.
- Cut by `max_results` whose candidates exceed the size limit → `max_results=`
  hint removed.
- Small search → unchanged, untruncated result (no summary keys).
- Empty matching lines: one file `e.txt` with 20,000 empty lines, pattern
  `^$`, `max_results=100_000`, `max_result_lines=100_000`. Call `_scan`
  directly: `cut_by == "size"`, `total == 20_000`, and
  `len(matches) <= RESULT_CHAR_LIMIT // MATCH_OVERHEAD` (the scan stopped early,
  not at `max_results`). Through `search_paths`: within the limit, no
  `max_results=` hint.

`tests/file_tools/test_search_limits.py`:

- `MATCH_OVERHEAD` is a lower bound: for a minimal entry
  `{"file": "a", "line": 1, "text": ""}`,
  `result_size({"details": [entry]}) - result_size({"details": []}) >=
  len("a") + MATCH_OVERHEAD`.
