# Step 4: Log writer records the response size

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_4.md`. Implement step 4 only, tests first. `traffic_log.py` must not import PyGithub or `requests`.

## WHERE

- `src/mcp_workspace/traffic_log.py`
- `src/mcp_workspace/github_operations/_client.py`, `.../ci_results_manager.py`
- `tests/github_operations/test_traffic_log.py`, `test_client_traffic_log.py`, `test_ci_results_manager_logs.py`

## WHAT

```python
def log_request(method, url, status, headers, started, *, token_id="-", body: object = None) -> None
def _body_size(body: object) -> str
```

## HOW

- `_client.py` wrapper, success path only: `body=output`. `ERR` and retry lines pass nothing.
- `ci_results_manager._download_and_extract_zip`, response line: `body=response.content`.
- The size is the 13th field, after the call chain.
- Update the module and `log_request` docstrings: only the size of a body is written.

## ALGORITHM

```
_body_size: str -> len(body.encode("utf-8", "replace")); bytes -> len(body); else "-"
fields = [...the 12 existing fields..., _body_size(body)]
line = " | ".join(f.replace("|", "%7C") for f in fields)
```

A streamed response passes a response object, which gives `-`.

## DATA

Decimal byte count or `-`. A 304 has an empty string body and shows `0`.

## TESTS

- `test_line_fields` expects 13 fields.
- Size: ASCII and non-ASCII text, bytes, `""` → `0`, `None` and any other object → `-`.
- A `|` in the command and in the URL keeps 13 fields.
- Client wrapper (fake `__requestRaw`): size of the returned text; 304 → `0`; non-string output → `-`; both hops of a redirect show the final size; `ERR` and retry lines end in `-`.
- CI ZIP: the size is the ZIP's byte length. In `test_http_404_logs_status` give the mock `content` and assert its length.
- Slow or integration tests: none.
