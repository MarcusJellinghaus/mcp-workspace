# Step 3 — Report tool: both line formats, budget windows, explained share

See [summary.md](./summary.md), section "Report tool".

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_3.md`). Implement step 3 test-first: write `tests/tools/test_traffic_log_report.py`, then extend `tools/traffic_log_report.py`, and make the project's checks pass. Also run ruff check and the format check on `tools/` (`target_directories=["tools"]`; format with `check_only=True`), and `check_file_size(max_lines=750)`. Stdlib only; `mcp_workspace.config` is allowed only in `default_dir()`. One commit.

## Precondition

Every file stays at most 750 lines. If `tools/traffic_log_report.py` would go over, move the window logic (`Window`, `new_windows`, `heuristic_windows`, `flag_windows`, `selection_bounds`, `window_length`, `has_rate_data`, `WINDOW_SECONDS`, `RESET_TOLERANCE`, `RESET_JUMP` and the helpers they need) into `tools/traffic_log_windows.py`. `traffic_log_report.py` imports it from there. The window tests then go into their own mirrored file, `tests/tools/test_traffic_log_windows.py`, which imports `from tools.traffic_log_windows import ...`. The same rules apply to the new module: stdlib only, and ruff and the format check run on `tools/`.

## WHERE

- `tools/traffic_log_report.py` (existing, from PR #505)
- `tests/tools/test_traffic_log_report.py` (new). Imports `from tools.traffic_log_report import ...`, the same way `tests/test_read_github_deps.py` does.

## WHAT

Constants:
- `WINDOW_SECONDS = {"search": 60, "core": 3600, "graphql": 3600}`, default 3600.
- `RESET_TOLERANCE = 5` (seconds).

`Line` (frozen dataclass) gains these fields:
- `host: str`: `"(old)"` for old lines.
- `token: str`: `"(old)"` for old lines.
- `used: int | None`
- `reset: int | None`
- `new_format: bool`

`Window` (dataclass) replaces the old `Window`:
```
resource: str; fmt: str ("new" | "old"); start: datetime; end: datetime
spent: int; logged: int; last_ts: datetime
tokens: set[str]; counter: Counter[str]; flags: list[str]
explained -> float | None   # logged / spent, None when spent == 0
coverage  -> float | None   # new: (last_ts - start) / length; old: None
```

Functions:
- `parse_line(raw: str, source: str) -> Line | None`: splits `raw.rstrip("\n")` on `" | "`. 12 fields means new format, 8 means old, anything else returns `None`. Never use `.strip()`: an old line with an empty call chain ends in `" | "`.
- `window_length(resource: str) -> timedelta`
- `has_rate_data(line: Line) -> bool`: new lines need both `used` and `reset`; old lines need `remaining`.
- `new_windows(lines: list[Line], key: str) -> list[Window]`: new-format lines with rate data.
- `heuristic_windows(lines: list[Line], key: str) -> list[Window]`: the existing `budget_windows` logic for old-format lines. It keeps high, low and last in a private helper dataclass and returns `Window`s with `spent = max(high - low + 1, 0)` and `end = start + window_length`.
- `flag_windows(windows: list[Window], old_lines: list[Line], bounds: tuple[datetime, datetime], min_explained: int) -> None`: adds flags in place.
- `selection_bounds(files: list[Path], last: timedelta | None, now: datetime) -> tuple[datetime, datetime]`: start is `now - last`, or local midnight of the first file's date. End is `min(local midnight after the last file's date, now)`. `now` must be timezone-aware. Both bounds are returned as timezone-aware UTC datetimes: local midnight is built aware, then converted with `.astimezone(UTC)`. That way they compare with the aware `Line.ts` and with `datetime.fromtimestamp(reset, UTC)`. A naive bound raises `TypeError` in those comparisons.
- `process_key(line: Line) -> str`: `f"{host} {pid}"` for new lines, `f"{file date} {pid}"` for old lines.
- `window_key(line, key)`: `"pid"` uses `process_key`. The other choices are unchanged.

## HOW

- `main()`:
  - `all_lines` are the lines selected by file or `--last`. Windows are built from `all_lines`.
  - `ranked` is `all_lines` filtered by `--command` / `--filter`. Rankings, the per-process list and the time profile use `ranked`.
  - If `ranked` is empty, whether or not `all_lines` is, `main()` keeps the current behaviour: it prints `No matching lines.` to stderr and returns 1 before `report()` runs. So `report()` always gets a non-empty `ranked`, and `hours_between`, `max()` over the profile buckets and `table()` with `total=0` are never reached.
- New argument `--min-explained` (int, default 90).
- `report(all_lines, ranked, bounds, args)` prints these sections, reusing `table()` wherever possible:
  1. Header.
  2. "Budget per resource": one row per resource and format with windows, logged and spent.
  3. "Budget windows": the last `--windows` windows per resource. Columns: resource, fmt, start–end, spent, logged, explained %, coverage %, tokens, flags, top `--window-key` keys.
  4. "Lines without rate-limit headers (per hour)": hour → count.
  5. Rankings: the existing ones plus "By host" and "By token" through `table()`.
  6. "By process", keyed by `process_key`.
  7. Per-N-minute profile.
  8. Durations.
- Module docstring: both line formats, how windows are formed, what spent, logged, explained and coverage mean, and the flags.

## ALGORITHM

```
new_windows: per resource, sort rate-data lines by reset
    start a new group when line.reset - group's first reset > RESET_TOLERANCE
    per group: end = fromtimestamp(first reset, UTC); start = end - window_length(resource)
               spent = max(used); logged = len; last_ts = max(ts); tokens = {token}; counter by key
flag_windows: partial if start < bounds[0] or end > bounds[1]
    mixed (new only) if any old line of same resource has start <= ts <= end
    ">100%" if explained > 1; f"<{min}%" if new, core, not partial and explained < min/100
    both explained checks are skipped when explained is None (spent == 0), so no None comparison
```

## DATA

- `new_windows` and `heuristic_windows` return `list[Window]` in start order.
- Flags are a list of strings drawn from `"partial"`, `"mixed"`, `">100%"` and `"<90%"` (the number comes from `--min-explained`).

## Tests (write first): `tests/tools/test_traffic_log_report.py`

Build lines with small helpers, e.g. `_new(ts, resource="core", used=10, reset=R, token="aaaa1111")`, which returns the raw 12-field string, and `_old(...)`, which returns the raw 8-field string.

- Parsing:
  - A new line gives all fields; `-` for used or reset gives `None`.
  - An old line gives `host == "(old)"`.
  - An old line with an empty call chain (ending in `" | "`) still parses as old format.
  - A line with another field count, or a bad timestamp, gives `None`.
- `normalise_path`: numbers, SHA, ref, owner/repo and query keys collapse (keep the existing behaviour).
- `new_windows`:
  - Resets 3 s apart form one window; 10 s apart form two.
  - Spent is `max(used)`.
  - Two tokens in one window are both listed.
  - `core` and `search` lines are never grouped together.
  - The `search` window length is 60 s.
  - Lines without rate data are ignored.
- `heuristic_windows`: a falling remaining sequence gives one window with the expected spent; a jump above `RESET_JUMP` starts a new one.
- `flag_windows`:
  - `partial` when the window starts before the bounds.
  - `mixed` when an old `core` line falls inside a new `core` window.
  - `>100%` when logged > spent.
  - `<90%` only on new-format, non-partial `core` windows, never on `search`.
  - A parametrized case: a new-format `core` window with `max(used) == 0` (e.g. only 304 responses) gets neither `>100%` nor `<90%` and raises nothing.
- `has_rate_data` returns `False` for a line with `- -`.
- `selection_bounds` (with an aware `now`):
  - With `last` set, start is `now - last`.
  - Without `last` (the `--days` and `--all` file lists), start is local midnight of the first file's date.
  - End is `now` when the last file's date is today, and local midnight after the last file's date for a past file.
  - Both bounds are timezone-aware and compare with an aware `Line.ts` without `TypeError`.
- `main(["--dir", str(tmp_path), "--all", "--command", "x"])` on a small file returns 0. The window section still counts lines whose command doesn't match (check with `capsys`).
- `main(["--dir", str(tmp_path), "--all", "--command", "nomatch"])` on a non-empty file returns 1 and prints `No matching lines.` to stderr.
