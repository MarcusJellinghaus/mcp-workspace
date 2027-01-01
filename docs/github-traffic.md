# GitHub traffic: where the token budget goes

The traffic log writes one line per GitHub HTTP request (see [Line format](#line-format)). `tools/traffic_log_report.py` ranks those lines and checks, per budget window, how much of the budget GitHub reports as spent the log explains.

## Line format

```
timestamp | host | pid | token | command | METHOD path | status | resource remaining | used | reset | duration | call chain | size
2026-10-27T09:14:03.412+01:00 | DEV-PC | 18244 | 3f9a1c07 | vscodeclaude launch | GET /repos/o/r/actions/runs/123/jobs?page=2 | 200 | core 4211 | 789 | 1793092443 | 182ms | commands_vscodeclaude.execute_coordinator_vscodeclaude > checks.check_pr_health > ci_results_manager.CIResultsManager.get_latest_ci_status | 48213
```

A `|` inside a field is written as `%7C`. New fields are only ever appended at the end, and readers ignore fields they don't know.

Fields:

- `timestamp`: local ISO time with milliseconds and UTC offset.
- `host`, `pid`: machine name (`socket.gethostname()`) and process id.
- `token`: the first 8 hex characters of the token's sha256; `-` without a token. It identifies a token, not an account; all tokens of one account share one budget.
- `command`: set by the calling application; `mcp-workspace server` for this server; blank when unset.
- `METHOD path`: HTTP method and path, with query string.
- `status`: see below.
- `resource remaining`: `X-RateLimit-Resource` and `X-RateLimit-Remaining`; `-` when missing.
- `used`, `reset`: `X-RateLimit-Used` and `X-RateLimit-Reset` (epoch seconds, as sent); `-` when missing.
- `duration`: e.g. `182ms`; `-` on retry lines.
- `call chain`: `mcp_coder` / `mcp_workspace` frames as `module.function`, outermost first.
- `size`: size of the response body in bytes. A text body is measured after decoding, as UTF-8; a binary body by its byte length. It is `0` for a 304, and `-` when no body was read: no response, retry lines, `ERR` lines and streamed responses. It is not the network transfer, which is smaller with gzip.

Status values:

- HTTP status, e.g. `200`.
- `retry <status>` or `retry <ExceptionType>`: this attempt failed and another attempt follows (duration `-`).
- `ERR <ExceptionType> [status]`: the request failed. Hitting the rate-limit wait cap shows as `ERR RateLimitExceededExceedsMaxWait`.

Redirects (301/302) and 202 responses: each hop gets its own line. The line of the request that led to a hop repeats the final hop's status and headers, and its duration is cumulative (for 202 it includes PyGithub's 2 s wait). It repeats the final body's size too, so a size total counts that body once per such line. This holds only for requests through PyGithub.

Never written: the token, auth headers, request/response bodies (of a response body, only its size), GraphQL query text, and query strings of requests to hosts other than the API host (e.g. the signed blob URL a 302 redirects to). API request lines keep their query. A token ID (8-hex sha256 prefix) is written, never the token itself.

## Switching the log on

Set both keys in the `[github]` section of `config.toml`, for every account and machine that talks to GitHub, including the Jenkins service account:

```toml
[github]
traffic_log = true
traffic_log_dir = "C:/logs/github_traffic"
```

- `~` in `traffic_log_dir` is expanded, but to the home folder of the account that runs the process. A service account's `~` is its own profile folder. For a folder shared by several accounts, write the same absolute path in each account's `config.toml`.
- A relative `traffic_log_dir` lands under each process's working directory.
- Every account that logs to the folder needs write access. A failed lock or write skips the line and logs one warning per process; the request itself goes through.
- There is no environment-variable override: a process logs only if the `config.toml` of the account it runs under switches the log on.
- The settings are read once per process. An unreadable `config.toml` is the exception: nothing is logged, a warning names the file and the error type (with the position for a TOML syntax error, never file content), and the file is read again on the next request. The warning appears once per problem.

## Running the report

```
python tools/traffic_log_report.py                  # today's file
python tools/traffic_log_report.py --days 3         # last 3 daily files
python tools/traffic_log_report.py --date 2026-12-17 --date 2026-12-18
python tools/traffic_log_report.py --last 2h        # last 2 hours
python tools/traffic_log_report.py --all            # every file
```

The script imports `tools/traffic_log_data.py`, so keep both files together in `tools/`.

- `--days`, `--date`, `--last` and `--all` select the time range; use one of them.
- `--dir <folder>` reads a folder other than the one this machine's `config.toml` configures.
- `--command <text>` and `--filter <text>` narrow the rankings only (command contains the text; path or call chain contains the text). Budget windows and explained shares are always built from all selected lines.
- `--window-key` sets what the window table counts per window: `command` (default), `endpoint`, `caller`, `pid` or `repo`.
- `--min-explained <percent>` sets the threshold of the `<N%` flag (default 90).
- `--sort size` orders the rankings by total response size instead of request count (`--sort count`, the default). Groups without any recorded size come last.
- `--windows`, `--top`, `--depth`, `--bucket`, `--width` and `--keep-repo` shape the output; `--help` lists them.

Each ranking shows a `304` column (how many of the counted lines are 304 answers; the count includes them), `bytes` (total response size) and `avg` (average size). Both size columns cover only the lines that recorded a size, and show `-` when none did.

Lines the report can't read are left out, and a warning on stderr counts them by reason. The count covers all selected files, also the part outside `--last`.

## What the numbers mean

**Budget window.** GitHub resets a budget one hour after its first request (60 s for `search`). New-format lines are grouped by `(resource, reset)`, where `reset` is `X-RateLimit-Reset`; resets up to 5 s apart count as one window. Lines are not grouped by token, because all tokens of one account share one budget. The `tokens` column lists the token IDs seen in a window.

One token can have two open windows of one resource: GitHub runs two `core` and two `graphql` counters, with resets minutes apart, and the endpoint decides which one a request counts against. The report lists them as separate windows. `get_rate_limit_status()` keeps them apart too and reports the open one with the least budget left.

Per window:

- **Spent**: `max(X-RateLimit-Used)` over the window's lines — the budget GitHub reports as used.
- **Logged**: the number of lines in the window, without 304 answers.
- **304**: the number of 304 answers. GitHub's documentation says they are free; that is not measured yet ([#543](https://github.com/MarcusJellinghaus/mcp-workspace/issues/543)). They are left out of logged, explained and the "top" column, but their `used` value still counts for spent.
- **Explained**: logged / spent. It is an upper bound: `used` is seen only up to the window's last line, so budget spent after it, unlogged, is not in spent either.
- **Coverage**: (last line, 304 answers included, − window start) / window length. A low coverage means the window's later part is not seen, so the explained share says little about it.

Old-format lines (8 fields, written before the host and token fields existed) carry no `used` or `reset`. They are grouped by the fall of `X-RateLimit-Remaining` (a heuristic) and reported as `old` windows, without coverage.

Flags:

- `partial`: the window reaches outside the selected time range, so part of its lines may be in another file or outside `--last`.
- `mixed`: old-format lines of the same resource fall inside a new-format window. Its logged count misses them.
- `>100%`: more lines logged than budget spent. One cause: two accounts whose resets fall within the 5 s tolerance merge into one window, which then shows the larger `used` and the lines of both. Another: the two `core` counters of one token reset within 5 s and merge the same way.
- `<90%` (or `<N%` with `--min-explained`): a new-format `core` window, not partial, explained below the threshold.

## The 90 % criterion

On a normal working day, every non-partial new-format `core` window should be at least 90 % explained, i.e. carry no `<90%` flag. Search and GraphQL windows are shown but not judged; GraphQL `used` counts points, not requests, so its explained share is not a request share.

## What stays unexplained

- The `gh` CLI, IDE extensions and other tools using a token of the same account: they share the budget and write no log.
- Processes with the log off, or running under an account whose `config.toml` doesn't switch it on.
- This repository's own tests: the autouse fixture `_traffic_log_off` keeps the log off.
- Lines without rate-limit headers, such as redirect hops to the blob host and network-error retries: they join no window and are counted separately per hour.

## Clock skew

`reset` comes from GitHub's clock, timestamps from each host's clock. Skew between them shifts a window's start against its lines, and with it the `partial` flag and the coverage. The report doesn't correct for it.
