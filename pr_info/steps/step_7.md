# Step 7: Size ranking

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_7.md`. Implement step 7 only, tests first.

## WHERE

- `tools/traffic_log_data.py`, `tools/traffic_log_report.py`
- `tests/tools/test_traffic_log_data.py`, `test_traffic_log_report.py`, `_traffic_log_samples.py`

## WHAT

- `Line.size: int | None`
- `table(..., sort: str)`
- CLI: `--sort {count,size}`, default `count`, with help text

## HOW

- `parse_line`: `size = _int(parts[12]) if len(parts) > 12 else None`.
- Columns `bytes` (total) and `avg` are always printed in every `table()` ranking.
- Test samples `_new` get `size: str | None = None`; `None` keeps 12 fields.
- Update the report docstring (usage line for `--sort size`).

## ALGORITHM

```
sizes = [ln.size for ln in group if ln.size is not None]
total = sum(sizes), avg = round(total / len(sizes)); both "-" when sizes is empty
sort == "size": order by (not sizes, -sum(sizes)); else by -count
"(rest)" row: same two values over the cut-off lines
```

## DATA

`-` and missing fields are `None`. A 304 has size `0` and counts in the average.

## TESTS

- Parsing: number, `-`, 12-field and old lines.
- Total and average; lines without a size are not in the average; a 304 counts as `0`.
- `--sort size` reorders the rows and decides what `--top` keeps; groups without any size come last.
- A log without sizes prints `-`.
- Slow or integration tests: none.
