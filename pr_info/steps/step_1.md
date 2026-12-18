# Step 1 — Writing the log reliably: expand `~`, warn once on any skipped line

See [summary.md](./summary.md), section "Writing the log".

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_1.md`). Implement step 1 test-first: write the tests below, then change `config.py`, `traffic_log.py` and `README.md`, and make the project's checks pass. Do not change the line format; that is step 2. One commit.

## WHERE

- `src/mcp_workspace/config.py`: `get_traffic_log_dir()`
- `src/mcp_workspace/traffic_log.py`: `log_request`, `_append`, and a new module flag `_warned_skip`
- `tests/test_config.py`: class `TestGetTrafficLogDir`
- `tests/github_operations/test_traffic_log.py`
- `README.md`: "GitHub configuration" and "GitHub traffic log"

## WHAT

- `get_traffic_log_dir() -> Path | None`: returns `Path(value).expanduser()` for a configured string. The default path is unchanged.
- `_append(directory: Path, day: str, line: str) -> None`: raises `TimeoutError("traffic log file lock not acquired")` when `try_lock_fd` returns `False`. It no longer returns silently.
- `log_request(...)`: the existing broad `except` logs a WARNING the first time a line is skipped in this process, then sets `_warned_skip = True`. It keeps the existing DEBUG line with `exc_info`.
- `_warned_skip = False`: a module-level flag, like `_warned_missing` in `_client.py`.

## HOW

- `_warned_skip` is set inside `log_request` with `global _warned_skip  # noqa: PLW0603  # module-level state, reset by tests`.
- The warning text names the folder and the exception type, never the line or headers. For example: `"GitHub traffic log line skipped (%s: %s); further skipped lines are not reported"` with `directory` and `type(exc).__name__`.
- Tests that assert the warning reset the flag with `monkeypatch.setattr(traffic_log, "_warned_skip", False)`.

## ALGORITHM

```
log_request:
    directory = config.get_traffic_log_dir(); return if None
    try: build line; _append(...)            # _append raises on lock / mkdir / open / write failure
    except Exception as exc:
        if not _warned_skip: _warned_skip = True; logger.warning(..., directory, type(exc).__name__)
        logger.debug("Could not write traffic log line", exc_info=True)
```

## DATA

There are no new return values. `_append` still returns `None` and now raises on any failure.

## Tests (write first)

`tests/test_config.py`, class `TestGetTrafficLogDir`:
- `test_tilde_dir_is_expanded`: `monkeypatch.setenv` both `HOME` and `USERPROFILE` to `tmp_path / "home"`, write `traffic_log_dir = "~/gh"`, and assert the result is `tmp_path / "home" / "gh"`.

`tests/github_operations/test_traffic_log.py`:
- Replace `test_write_failure_is_logged_at_debug` with `test_write_failure_warns_once`. Reset `_warned_skip`, point the log at a file instead of a folder, call `log_request` twice, and assert exactly one WARNING record from `mcp_workspace.traffic_log`.
- `test_lock_failure_skips_line_and_warns`: reset `_warned_skip` and monkeypatch `mcp_workspace.traffic_log.try_lock_fd` to return `False`. Call `log_request`, then assert the daily file has no lines and one WARNING was logged.
- Rename `test_concurrent_processes_lose_no_lines` to `test_concurrent_processes_do_not_mix_lines`. Its docstring says the lines from N processes are neither mixed nor overwritten. Keep the assertions.

## README

- Line `traffic_log_dir`: add "`~` is expanded".
- "GitHub traffic log", replace the last sentence of the first paragraph: "Each line is written in one call under a file lock, so concurrent appends don't mix or overwrite lines. A line is skipped when the lock can't be taken in time or the write fails (for example, the folder isn't writable by this account); the first skipped line logs a warning once per process. The request itself is never affected."
- Delete the separate sentence at the end of the section, "A failed write skips the line and never affects the request." The replaced paragraph above now says this, including the warning.
