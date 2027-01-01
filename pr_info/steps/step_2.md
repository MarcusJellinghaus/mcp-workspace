# Step 2: Split the report (pure move)

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_2.md`. Implement step 2 only. This is a pure move as defined in `.claude/knowledge_base/refactoring_principles.md`: change no logic.

## WHERE

- New: `tools/traffic_log_data.py`, `tests/tools/test_traffic_log_data.py`, `tests/tools/_traffic_log_samples.py`
- Changed: `tools/traffic_log_report.py`, `tests/tools/test_traffic_log_report.py`, `src/mcp_workspace/github_operations/rate_limit_status.py`

## WHAT

Move to `tools/traffic_log_data.py`:

- Constants: `FILE_RE`, `SHA_RE`, `NUM_RE`, `REF_SEGMENTS`, `RESET_JUMP`, `RESET_TOLERANCE`, `WINDOW_SECONDS`, `DEFAULT_WINDOW_SECONDS`, `OLD`
- Classes: `Line`, `Window`, `_Track`
- Functions: `_int`, `parse_line`, `read_lines`, `normalise_path`, `repo_of`, `chain_leaf`, `window_length`, `has_rate_data`, `process_key`, `window_key`, `new_windows`, `heuristic_windows`, `flag_windows`

Everything else stays in the report.

Tests:
- Parsing, normalising, window and flag tests → `test_traffic_log_data.py`.
- `selection_bounds` and `main` tests stay.
- `R`, `BASE`, `SOURCE`, `_ts`, `_new`, `_old`, `_line` → `_traffic_log_samples.py`, names unchanged.

## HOW

The report must run as `python tools/traffic_log_report.py` without the package installed, and be importable as `tools.traffic_log_report`:

```python
if not __package__:  # run as a script: make `tools` importable
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.traffic_log_data import ...
```

Add a lint suppression for the late import only if a check asks for one.

- The new module has a docstring; move the "Line formats", "Budget windows" and "Flags" parts of the report docstring there. The report keeps purpose and usage. `build_parser` uses the first paragraph of the report docstring.
- In `rate_limit_status.py`, the comment naming `tools/traffic_log_report.py` now names `tools/traffic_log_data.py`.
- No re-exports for tests: tests import each name from the module that defines it.

## ALGORITHM

None.

## DATA

Unchanged.

## TESTS

- Add one subprocess test to `test_traffic_log_report.py`: `[sys.executable, "-S", "tools/traffic_log_report.py", "--dir", tmp, "--all"]` with an absolute script path, env `PYTHONIOENCODING=utf-8`, `encoding="utf-8"`. Expect exit code 0 and `## Budget windows`. `-S` hides the installed package.
- The number of existing tests is unchanged.
- Slow or integration tests: none.
