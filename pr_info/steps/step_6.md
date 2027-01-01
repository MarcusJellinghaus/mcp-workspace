# Step 6: 304 column in the rankings

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_6.md`. Implement step 6 only, tests first.

## WHERE

- `tools/traffic_log_report.py`, `tests/tools/test_traffic_log_report.py`

## WHAT

```python
def table(
    title: str, lines: list[Line], key: Callable[[Line], str],
    hours: float, top: int, width: int,
) -> None
```

## HOW

- `report` holds the rankings as `(title, key function)` pairs and calls `table` with `ranked`.
- `total` is `len(lines)`.
- "By process" and "Per N minutes" stay as they are.

## ALGORITHM

```
groups[key(line)].append(line)
ordered = sorted(groups.items(), key=lambda kv: -len(kv[1]))   # stable, like most_common
print rows for ordered[:top]; print "(rest)" for the lines of ordered[top:]
row: count, share, per h, 304 count, key
```

## DATA

`count` includes 304 answers; the `304` column says how many of them.

## TESTS

- `main` output: rows of several rankings show the right `304` numbers.
- The `(rest)` row counts the 304s of the cut-off groups (use `--top 1`).
- Row order is unchanged.
- Slow or integration tests: none.
