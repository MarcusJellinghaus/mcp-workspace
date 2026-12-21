# Step 4 — Content search: 30,000-character size limit

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step
(`pr_info/steps/step_4.md`) test-first: write the tests, see them fail,
implement, and make all checks pass. One commit.

## WHERE

- `src/mcp_workspace/file_tools/search.py` (`_scan`, `_content_result`, `search_paths`)
- `src/mcp_workspace/file_tools/search_limits.py` (`drop_limit_hints`)
- `tests/file_tools/test_search_limits.py`

## WHAT

```python
# search_limits.py
def drop_limit_hints(hints: list[str]) -> list[str]:
    """Remove the hints that name max_results / max_result_lines as liftable."""
```

`_content_result` gains the fitting; `note` / `glob_note` move into it (passed
as arguments) so they are counted before fitting.

## HOW

- `_scan`: after the existing `max_results` and `max_result_lines` checks, add a
  third: `chars_used + len(context) > RESULT_CHAR_LIMIT` → `cut_by = "size"`.
  Escaping only adds characters, so later matches could never fit; counting
  continues.
- `_content_result`: build the full result (details, totals, `note`,
  `glob_note`, capped skipped keys), then fit (see ALGORITHM).

## ALGORITHM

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

## Tests (`tests/file_tools/test_search_limits.py`)

Helper: `assert result_size(result) <= 30_000` in every test below.

- Large match set at default settings: 400 files × 3 matching 110-character
  lines → truncated; hints present; `details` a prefix of file order.
- Raised `max_result_lines=100_000`, `max_results=100_000` → within the limit;
  hints do not name `max_results=` / `max_result_lines=`.
- Large `context_lines=200` on long lines → the first match does not fit:
  `details == []`, `context_lines=0` hint present.
- Heavy JSON escaping: lines of `"\\\"\t\x01` repeated, plus non-ASCII text →
  within the limit, at least one match kept.
- Cut by `max_results` that also fits by size → `max_results=` hint kept.
- Cut by `max_results` whose candidates exceed the size limit → `max_results=`
  hint removed.
- Small search → unchanged, untruncated result (no summary keys).
