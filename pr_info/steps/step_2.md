# Step 2 — New line fields (host, token, used, reset) and token-ID plumbing

See [summary.md](./summary.md), sections "Traffic-log line format" and "Passing the token ID through".

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_2.md`). Implement step 2 test-first: update and add the tests below, then change `traffic_log.py`, `_client.py`, `ci_results_manager.py` and the README line format, and make the project's checks pass. Do not touch `tools/`; that is step 3. One commit.

## WHERE

- `src/mcp_workspace/traffic_log.py`
- `src/mcp_workspace/github_operations/_client.py`
- `src/mcp_workspace/github_operations/ci_results_manager.py`
- `tests/github_operations/test_traffic_log.py`
- `tests/github_operations/test_client_traffic_log.py`
- `tests/github_operations/test_ci_results_manager_logs.py`
- `README.md`: "GitHub traffic log"

## WHAT

`traffic_log.py`:
- `import hashlib`, `import socket`, and the module constant `_HOST = socket.gethostname() or "-"`.
- `make_token_id(token: str | None) -> str`: returns `hashlib.sha256(token.encode()).hexdigest()[:8]`, or `"-"` for `None` or `""`. This is the same sha256 as `base_manager._token_key`.
- `log_request(method, url, status, headers, started, *, token_id: str = "-") -> None`

`_client.py`:
- `_LoggingGithubRetry.__init__(self, *, api_host: str | None = None, token_id: str = "-", **kwargs)` stores `self.token_id`.
- `_LoggingGithubRetry.new(**kw)` sets `kw["token_id"] = self.token_id` next to `api_host`.
- `_LoggingGithubRetry.increment` passes `token_id=self.token_id` to `log_request`.
- `_install_traffic_log(client: Github, api_host: str | None, token_id: str = "-") -> None` passes `token_id=token_id` on both `log_request` calls in `wrapper`.
- `build_github_client(token, base_url)`:
  ```
  auth = Auth.Token(token)          # existing AssertionError stays first
  tid = make_token_id(token)
  client = Github(auth=auth, ..., retry=_LoggingGithubRetry(..., api_host=api_host, token_id=tid))
  _install_traffic_log(client, api_host, tid)
  ```

`ci_results_manager.py`, `_download_and_extract_zip`: `tid = make_token_id(self.github_token)`, passed as `token_id=tid` on both `log_request` calls.

## HOW

- Import `make_token_id` from `mcp_workspace.traffic_log`. The import already exists in both `github_operations` modules, so the layers don't change.
- The name `make_token_id` avoids clashing with the `token_id` parameters.
- Read `used` and `reset` with the existing `_header(headers, "x-ratelimit-used")` and `_header(headers, "x-ratelimit-reset")`.

## ALGORITHM

```
line = " | ".join([ts, _HOST, str(os.getpid()), token_id, _command, f"{method} {path}", status,
                   f"{resource} {remaining}", _header(h, "x-ratelimit-used"),
                   _header(h, "x-ratelimit-reset"), duration, _call_chain()])
```

## DATA

New field indices: 0 timestamp, 1 host, 2 pid, 3 token, 4 command, 5 `METHOD path`, 6 status, 7 `resource remaining`, 8 used, 9 reset, 10 duration, 11 call chain.

## Tests (write first)

`test_traffic_log.py`:
- `test_line_fields`: headers also contain `x-ratelimit-used: 789` and `x-ratelimit-reset: 1900000000`, and the call passes `token_id="abcd1234"`. Assert 12 fields: `fields[1] == socket.gethostname()`, `fields[2].isdigit()`, `fields[3] == "abcd1234"`, and `fields[4:11]` equal to command, path, status, `core 4211`, `789`, `1900000000`, `182ms`.
- Update the field indices: duration 6→10, `METHOD path` 3→5, `resource remaining` 5→7.
- `test_used_reset_missing_print_dash`: with `None` headers, fields 8 and 9 are `-`; `token_id` defaults to `-` (field 3).
- `TestMakeTokenId`: `make_token_id("abc") == hashlib.sha256(b"abc").hexdigest()[:8]`; `None` and `""` give `"-"`.

`test_client_traffic_log.py`:
- `test_e2e_non_rate_limit_403`: status index 4→6.
- `test_request_line_has_token_id`: through `_request()` (token `"tok"`), assert `lines[0].split(" | ")[3] == make_token_id("tok")`.
- `test_new_keeps_token_id`: `_LoggingGithubRetry(total=2, token_id="abcd1234").new(total=1).token_id == "abcd1234"`.
- `test_retry_line_has_token_id`: an `increment` with `token_id="abcd1234"` writes a line whose field 3 is `abcd1234`.
- `test_build_github_client_passes_token_id`: with `Github` patched, `mock_github.call_args.kwargs["retry"].token_id == make_token_id("tok")`.
- `test_retry_without_token_id_defaults_to_dash`: `_LoggingGithubRetry(total=2).token_id == "-"`.
- Existing substring assertions (e.g. `"GET /x | 200 | core 4211"`) still match the new order. Leave them unchanged unless they fail.

`test_ci_results_manager_logs.py`, `TestDownloadTrafficLog`:
- `test_line_has_token_id`: field 3 of the written line equals `make_token_id("test_token")`.

## README ("GitHub traffic log")

- Replace the format block and example line with the 12-field format, the example line including a host, a token ID, `used` and `reset`.
- Field list additions:
  - `host`: machine name (`socket.gethostname()`).
  - `token`: the first 8 hex characters of the token's sha256, `-` without a token. It identifies a token, not an account; all tokens of one account share one budget.
  - `used`: `X-RateLimit-Used`, `-` when missing.
  - `reset`: `X-RateLimit-Reset` (epoch seconds, as sent), `-` when missing.
- "Never written" paragraph: add "a token ID (8-hex sha256 prefix) is written, never the token itself".
