# Summary — #500 GitHub request budget: make the traffic log explain where the token budget goes

## Goal

Make the GitHub traffic log explain token usage:

- Every line says which host, token, budget window and caller it belongs to.
- Every process with a `config.toml` can log, and a skipped line is no longer silent.
- The report tool `tools/traffic_log_report.py` checks per budget window how much of the spent budget the log explains.

Traffic cuts (ETag, polling intervals, cache lifetimes) are out of scope.

## Architectural / design changes

### Traffic-log line format (breaking for line parsers)

Old line, 8 fields:

```
timestamp | pid | command | METHOD path | status | resource remaining | duration | call chain
```

New line, 12 fields. The call chain stays last.

```
timestamp | host | pid | token | command | METHOD path | status | resource remaining | used | reset | duration | call chain
```

- `host`: `socket.gethostname()`, read once at import of `traffic_log` (module constant `_HOST`).
- `token`: the first 8 hex characters of `sha256(token)`, or `-` without a token. Computed once per client by `traffic_log.make_token_id()`. Never the token, and not `format_token_fingerprint`.
- `used` and `reset`: the `X-RateLimit-Used` and `X-RateLimit-Reset` headers as sent (reset in epoch seconds), or `-` when missing.

### Passing the token ID through

- `traffic_log.log_request(..., *, token_id: str = "-")`: a new keyword. Existing callers keep working.
- `build_github_client` computes the ID after `Auth.Token(token)`, so the existing AssertionError still comes first. It passes the ID to:
  - `_LoggingGithubRetry(token_id=...)`. The attribute is copied in `new()`, because urllib3 copies retry objects through `new()`.
  - `_install_traffic_log(client, api_host, token_id)`, the wrapper around `__requestRaw`.
- `CIResultsManager._download_and_extract_zip` computes the ID from `self.github_token`.
- `make_token_id` lives in `traffic_log.py`, the utilities layer below `github_operations`, so the import-linter and tach layers don't change.

### Writing the log

- `config.get_traffic_log_dir()` expands `~` in `traffic_log_dir`.
- `traffic_log._append` raises `TimeoutError` when the file lock can't be taken; until now it returned silently. Every write failure (lock, mkdir, open, write) now takes the one existing `except` path in `log_request`: the line is skipped and a WARNING is logged once per process (module flag `_warned_skip`, reset by tests through monkeypatch).

### Report tool (`tools/traffic_log_report.py`, stdlib only)

- Reads both formats. It tells them apart by field count after `rstrip("\n")`: 8 fields is old, 12 is new.
- One `Window` dataclass covers both formats:
  - New format: lines grouped by `(resource, reset)`, merging resets within `RESET_TOLERANCE = 5` s. Spent = `max(used)`; the token IDs seen are listed.
  - Old format: the existing remaining-sequence heuristic, converted to `Window`.
- Window length per resource: `search` 60 s, `core` and `graphql` 3600 s.
- Columns per window: spent, logged, explained share (logged / spent), coverage, top keys (`--window-key`), and flags: `partial`, `mixed`, `>100%`, `<N%`.
- The `<N%` check (`--min-explained`, default 90) applies only to new-format `core` windows that are not partial.
- Windows and explained shares are built from all selected lines. `--command` and `--filter` apply to the rankings only.
- Lines without rate-limit headers are counted per hour and never added to a window.
- New rankings "By host" and "By token" reuse the existing `table()`. Process key: `host pid` for new lines, `file date pid` for old lines.

### Docs

- New `docs/github-traffic.md`: how to switch the log on, run the tool, and read its output.
- README keeps the line format and links to the new doc.
- Release-notes entry.

## Files created or modified

| File | Change | Step |
|---|---|---|
| `src/mcp_workspace/config.py` | `expanduser()` on `traffic_log_dir` | 1 |
| `src/mcp_workspace/traffic_log.py` | lock failure raises; warn once; `_HOST`, `make_token_id`, `token_id` kw, `used`/`reset`, new field order | 1, 2 |
| `src/mcp_workspace/github_operations/_client.py` | token ID in `build_github_client`, `_LoggingGithubRetry`, `_install_traffic_log` | 2 |
| `src/mcp_workspace/github_operations/ci_results_manager.py` | pass `token_id` to `log_request` | 2 |
| `tests/test_config.py` | `~` expansion test | 1 |
| `tests/github_operations/test_traffic_log.py` | warn-once and lock-failure tests, renamed concurrency test, new field positions | 1, 2 |
| `tests/github_operations/test_client_traffic_log.py` | new field positions, token-ID tests | 2 |
| `tests/github_operations/test_ci_results_manager_logs.py` | token-ID field test | 2 |
| `tools/traffic_log_report.py` | both formats, windows, flags, host/token rankings | 3 |
| `tests/tools/test_traffic_log_report.py` (new) | parsing, normalisation, window grouping, flags | 3 |
| `README.md` | write-failure sentences, `~`, line format, fields, "never written", link | 1, 2, 4 |
| `docs/github-traffic.md` (new) | how-to and meaning of the numbers | 4 |
| `docs/release-notes.md` | entry for the new line format | 4 |

No new packages, modules or dependencies in `src/`, and no layer changes in `.importlinter` or `tach.toml`.

## Steps

1. Writing the log reliably: expand `~`, warn once on any skipped line, README corrections.
2. New line fields and token-ID plumbing.
3. Report tool: both formats, budget windows, explained share, with unit tests.
4. Docs: `docs/github-traffic.md`, README link, release notes.
