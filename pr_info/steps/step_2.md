# Step 2: preview reply

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_2.md`. Step 1 is done. Implement
> step 2 only, test first. Produce one commit with all checks passing.

## WHERE

- `src/mcp_workspace/file_tools/replace.py`
- `tests/file_tools/test_replace_preview.py` (new)

## WHAT

```python
def format_preview(targets: Targets, plan: Plan, expected_count: int | None) -> str
def _fit_lines(lines: list[str], budget: int) -> list[str]  # appends "… N more files"
```

## DATA

At most `RESULT_CHAR_LIMIT` characters:

```
Preview, nothing written: 573 matches in 119 files
tests/tools/test_sample_fields.py   18
tests/tools/test_hyper.py           12
… 117 more files
Samples:
  tests/set_samples.py:97
  - filepath=str(path),
  + file_path=str(path),
To write: dry_run=false, expected_count=573
```

## HOW

- Files sorted by count, largest first; ties keep file order. Unchanged files end in
  `(unchanged)`.
- Up to 5 samples, one per file, from the files with the most matches.
- Optional sections: `targets.notes`; skipped files with reason (first `SKIPPED_LIMIT`, then
  the total); "The real run will be refused, no write access:" with path and reason;
  `expected_count=N differs: found M matches`.
- No "To write" line when there are no matches or a file is refused.
- No matches: first line `0 matches, nothing written`, followed by notes and skipped files.

## ALGORITHM

```
build header and every section except the file list
cap the refusal list with _fit_lines (fixed share, e.g. 8_000 characters)
file list = _fit_lines(all lines, RESULT_CHAR_LIMIT - length of the other sections)
join header, file list, other sections
```

## TESTS

`tests/file_tools/test_replace_preview.py`:

- totals, order, `(unchanged)`, sample lines, "To write" line
- preview writes nothing
- zero matches
- `expected_count` mismatch is reported, not raised
- read-only file is listed and there is no "To write" line
- skipped files listed and capped
- many files with long paths and long lines: reply within the limit, ends the list with
  `… N more files`, long sample lines shortened

Slow or integration tests: none.
