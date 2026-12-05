# Step 3 — Recording in `CIResultsManager._download_and_extract_zip`

## LLM prompt
> Read `pr_info/steps/summary.md`, then implement **step 3** as described in `pr_info/steps/step_3.md`.
> Steps 1–2 are already merged on this branch. TDD: tests first, then the code. Use only the MCP tools
> listed in `.claude/CLAUDE.md`. Run pylint, pytest (`extra_args: ["-n", "auto"]`) and mypy; all must
> pass. Run `run_format_code`, then make exactly one commit with `git_commit` (explicit `paths`).

## Precondition
`src/mcp_workspace/github_operations/rate_limit_status.py` exports `record_rate_limit`.
If not, write one line to `pr_info/.blocked.txt` and stop.

## WHERE
- Modify: `src/mcp_workspace/github_operations/ci_results_manager.py`
- Modify: `tests/github_operations/test_ci_results_manager_logs.py`

## WHAT
No new functions. One added call in `_download_and_extract_zip(self, url: str) -> dict[str, str]`.

## HOW
- Imports: `from urllib.parse import urlsplit`, `from .rate_limit_status import record_rate_limit`.
- This path bypasses the PyGithub requester (plain `requests.get`), so the `_client.py` hooks never see it.

## ALGORITHM
```
response = requests.get(url, ...)            # unchanged, incl. the except branch (no response there)
first = response.history[0] if response.history else response   # unchanged
record_rate_limit(urlsplit(url).hostname, first.headers)       # NEW, before raise_for_status
log_request("GET", url, str(response.status_code), first.headers, start)   # unchanged
response.raise_for_status()                                    # unchanged
```

## DATA
No new return values.

## Tests (`test_ci_results_manager_logs.py`, following the file's existing `requests.get` mocks)
- A response with rate-limit headers (`x-ratelimit-resource: core`) and no history → `get_rate_limit_status()["core"]` is recorded for `api.github.com`.
- With a redirect history, the headers of `history[0]` are recorded, not the final blob response's.
- `raise_for_status` raising `HTTPError` (e.g. 403 with rate headers) → the record still exists.
- The headers of existing mocks are `Mock` objects or missing → no exception (recording never raises).

## Checks
pylint, pytest (`-n auto`), mypy.
