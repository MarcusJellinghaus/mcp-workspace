# Step 5: 304 answers in the budget sections

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_5.md`. Implement step 5 only, tests first.

## WHERE

- `tools/traffic_log_data.py`, `tools/traffic_log_report.py`
- `tests/tools/test_traffic_log_data.py`, `test_traffic_log_report.py`, `_traffic_log_samples.py`

## WHAT

```python
@dataclass
class Window:
    resource: str; fmt: str; start: datetime; end: datetime
    spent: int = 0
    lines: list[Line] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    # properties: logged_lines, logged, not_modified, tokens, last_ts
    # explained and coverage stay

def new_windows(lines: list[Line]) -> list[Window]
def heuristic_windows(lines: list[Line]) -> list[Window]
```

## HOW

- The stored `logged`, `last_ts`, `tokens` and `counter` fields go; both builders only collect lines and set `spent`.
- `report_windows` builds "top command" as `Counter(window_key(ln, args.window_key) for ln in w.logged_lines)`.
- Both budget tables get a `304` column right after `logged`, always printed.
- Test samples `_new` and `_old` get a `status: str = "200"` argument.
- Docstrings: "logged" leaves out 304 answers.

## ALGORITHM

```
logged_lines = [ln for ln in lines if ln.status != "304"]
logged = len(logged_lines); not_modified = len(lines) - logged
tokens, last_ts: over all lines
spent: new = max(used), old = high - low + 1, both over all lines
```

## DATA

`explained = logged / spent`, so the `>100%` and `<N%` flags follow without changes.

## TESTS

- New and old windows: 304 lines are not in `logged`, are in `not_modified`, and their `used` / `remaining` still sets `spent`.
- `>100%` is not raised by 304 lines.
- Coverage counts a trailing 304.
- `main` output: the `304` column in both tables; "top command" and the per-resource "logged" leave 304 out.
- Existing window tests drop the key argument.
- Slow or integration tests: none.
