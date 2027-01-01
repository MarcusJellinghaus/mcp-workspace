# Step 3: Report reads additional fields and reports unreadable lines

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_3.md`. Implement step 3 only, tests first.

## WHERE

- `tools/traffic_log_data.py`, `tools/traffic_log_report.py`
- `tests/tools/test_traffic_log_data.py`, `tests/tools/test_traffic_log_report.py`, `tests/tools/_traffic_log_samples.py`

## WHAT

```python
BAD_FIELDS = "wrong number of fields"
BAD_TIMESTAMP = "unreadable timestamp"

def parse_line(raw: str, source: str) -> Line | str: ...              # str = reason
def read_lines(files: Iterable[Path], skipped: Counter[str]) -> Iterator[Line]: ...
```

## HOW

- `_line` in the test samples asserts `isinstance(parsed, Line)`.
- `main` prints the warning to stderr once, before any "no lines" message.
- Update the docstrings: 12 or more fields is the new format; extra fields are ignored.

## ALGORITHM

```
len(parts) >= 12 -> new format, take parts[:12]; len == 8 -> old; else BAD_FIELDS
bad timestamp -> BAD_TIMESTAMP
read_lines: a str result counts into skipped[reason]
main: if skipped: print one "WARNING: N lines ... could not be read (reason: n, ...);
      counted over the selected files, not --last"
      if no line was read and skipped: print "No line could be read."; return 1
```

## DATA

`skipped`: `Counter` of reason → number of lines. The warning never contains line content.

## TESTS

- A line with 13 or 15 fields parses like the 12-field one (replaces the `_new() + " | extra"` invalid case).
- Wrong field counts and bad timestamps return their reason.
- `main`: one warning with the total and both reasons, no line content; also counted when `--last` would exclude everything else.
- `main` with only unreadable lines says "No line could be read." and not "No matching lines.".
- A file with 8-, 12- and 13-field lines reads without a warning.
- Slow or integration tests: none.
