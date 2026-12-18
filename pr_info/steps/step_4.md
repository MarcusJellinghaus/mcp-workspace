# Step 4 — Docs: `docs/github-traffic.md`, README link, release notes

See [summary.md](./summary.md), section "Docs".

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_4.md`). Write `docs/github-traffic.md`, link it from the README section "GitHub traffic log", and add the release-notes entry. Docs only; no code changes. Keep every file at most 750 lines. One commit.

## WHERE

- `docs/github-traffic.md` (new)
- `README.md`: one link sentence in "GitHub traffic log"
- `docs/release-notes.md`: a new entry at the top

## WHAT: `docs/github-traffic.md` sections

1. **Switching the log on**
   - Set `traffic_log = true` and `traffic_log_dir` in the `[github]` section of `config.toml`, for every account and machine that talks to GitHub, including the Jenkins service account.
   - `~` is expanded, but a service account's `~` is its own profile folder. A folder shared by several accounts needs the same absolute path in each `config.toml`.
   - A relative `traffic_log_dir` still lands under each process's working directory.
   - The folder must be writable by every account that logs to it. A failed lock or write skips the line and logs one warning per process.
   - There is no environment-variable override.
2. **Running the report**
   - `python tools/traffic_log_report.py` with `--days`, `--date`, `--last` or `--all`.
   - `--dir` reads a folder other than this machine's configured one.
   - `--command` / `--filter` narrow the rankings only.
   - `--window-key`, `--min-explained`.
3. **What the numbers mean**
   - Budget window: GitHub resets the budget one hour after its first request (60 s for `search`). New lines are grouped by `(resource, reset)`, not by token, because all tokens of one account share one budget.
   - **Spent**: `max(X-RateLimit-Used)` in the window.
   - **Logged**: lines in the window.
   - **Explained**: logged / spent. It is an upper bound, because `used` is only seen up to the last logged line.
   - **Coverage**: (last logged line − window start) / window length. It shows how far to trust the explained share.
   - Old-format lines use the remaining-sequence heuristic and are reported separately. A new-format window that also contains old-format lines is flagged `mixed`.
   - The `partial`, `>100%` and `<90%` flags. `>100%` can mean two accounts whose resets fall within the 5 s tolerance and merged into one window.
4. **The 90 % criterion**: on a normal working day, every non-partial new-format `core` window should be at least 90 % explained. Search and GraphQL windows are shown but not judged; GraphQL `used` counts points, not requests.
5. **What stays unexplained**
   - `gh` CLI, IDE extensions and other tools of the same account, which share the budget.
   - Processes with the log off, or with another account's `config.toml`.
   - This repository's own tests: the autouse fixture `_traffic_log_off` never logs.
   - Lines without rate-limit headers (redirect hops to the blob host, network-error retries), counted separately per hour.
6. **Clock skew**: `reset` is GitHub's clock and timestamps are each host's, so skew shifts the partial and coverage checks. This is documented, not corrected.

## README

At the end of the "GitHub traffic log" section: "How to switch the log on for every account and machine, and how to read the budget report: [docs/github-traffic.md](docs/github-traffic.md)."

## Release notes (top of `docs/release-notes.md`)

```
## Next minor release — traffic log: host, token ID, budget window (#500)

- Traffic-log lines have 12 fields: `timestamp | host | pid | token | command | METHOD path | status | resource remaining | used | reset | duration | call chain`. `token` is an 8-hex sha256 prefix of the token (`-` without one); `used` / `reset` are `X-RateLimit-Used` / `X-RateLimit-Reset`. Parsers of the old 8-field format must change; `tools/traffic_log_report.py` reads both.
- `traffic_log_dir` expands `~`.
- A skipped line (lock, folder or write failure) logs a warning once per process instead of being skipped silently.
- `log_request` takes a keyword `token_id` (default `-`).
```
