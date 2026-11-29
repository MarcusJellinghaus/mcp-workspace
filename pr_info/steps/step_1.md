# Step 1 — Default-setup probe in `verify_github_security`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_1.md`)
> only. Follow TDD: update and add the tests first, then the implementation. Follow the
> repo's `.claude/CLAUDE.md` (MCP tools only; pytest with `extra_args=["-n", "auto"]`).
> Run pylint, pytest, mypy and lint-imports; all must pass. Run `run_format_code`, then
> make exactly one commit with `git_commit` (explicit `paths`).

## WHERE

- `src/mcp_workspace/github_operations/_security_probes.py`
- `tests/github_operations/test_security_probes.py`

## WHAT

```python
_SECURITY_KEYS: tuple[str, ...] = (
    "dependabot_alerts",
    "dependabot_security_updates",
    "secret_scanning",
    "secret_scanning_push_protection",
    "code_scanning_alerts",
    "codeql_default_setup",  # new, last
)

def _probe_default_setup(repo: Repository) -> CheckResult:
    """Probe CodeQL default setup via GET {repo.url}/code-scanning/default-setup."""
```

## HOW

- Place `_probe_default_setup` next to `_probe_dependabot_alerts`. It uses the imports
  the module already has (`GithubException`, `format_rate_limit_error`, `CheckResult`).
- In `verify_github_security`'s return dict, add
  `"codeql_default_setup": _probe_default_setup(repo)` as the **last** entry.
  The repo-unresolvable branch already iterates `_SECURITY_KEYS`, so it needs no change.
- Docstrings: reword, don't swap "five" for "six".
  - Module docstring: drop "these five checks … three GitHub API shapes involved";
    say the checks take their tri-state directly from the GitHub API responses.
  - `verify_github_security`: "Probe the read-only GitHub repository security settings",
    "exactly the keys in `_SECURITY_KEYS` order".
- The docstring of `_probe_default_setup` notes: `requestJsonAndCheck` does not return
  the status, so a non-200 status below 400 is caught by the body-shape check
  (`unexpected response`).

## ALGORITHM

```
try:
    _, data = repo.requester.requestJsonAndCheck("GET", f"{repo.url}/code-scanning/default-setup")
    state = data.get("state") if isinstance(data, dict) else None
    if state == "not-configured": return CheckResult(ok=False, value="not configured", severity="warning")
    languages = data.get("languages") if state == "configured" else None
    if isinstance(languages, list) and all(isinstance(x, str) for x in languages):
        return CheckResult(ok=True, value=", ".join(languages) or "no languages", severity="warning")
    error = "unexpected response"
except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
    error = format_rate_limit_error(exc) or (f"HTTP {exc.status}" if isinstance(exc, GithubException) else f"network error: {exc}")
return CheckResult(ok=None, value="not accessible", severity="warning", error=error)
```

The `except` keeps the same order as the code-scanning probe: rate limit, then
`GithubException.status`, then network error. An explicit `if/elif/else` is fine
if it reads better than the `or` chain.

## DATA

`CheckResult` (`ok`, `value`, `severity="warning"`, optional `error`). No new fields.

## Tests (write first) — `tests/github_operations/test_security_probes.py`

1. `test_security_keys_order`: add `"codeql_default_setup"` last.
2. `TestVerifyGithubSecurity._make_repo`: add a keyword `default_setup: Any`
   (default `{"state": "configured", "languages": ["python"]}`). Replace
   `requestJsonAndCheck.return_value` with a URL dispatcher `side_effect`:
   ```python
   def respond(verb: str, url: str, **kwargs: Any) -> tuple[dict[str, Any], Any]:
       if url.endswith("/code-scanning/default-setup"):
           return ({}, default_setup)
       return ({}, [])
   ```
   `test_all_enabled` then holds for all six keys, and `test_repo_not_accessible` /
   `test_manager_construction_raises` cover the new key through `_SECURITY_KEYS`.
3. `test_code_scanning_alerts_request_shape`: pick the call from
   `requestJsonAndCheck.call_args_list` whose `args[1]` ends with `/code-scanning/alerts`
   (not `call_args`). Add `test_default_setup_request_shape` that does the same for
   `/code-scanning/default-setup` and asserts `args[0] == "GET"`.
4. New `TestProbeDefaultSetup`. Call `_probe_default_setup(repo)` directly. `repo` is a
   `Mock` with `url` set and `requestJsonAndCheck` returning `({}, body)` or raising
   `side_effect`. Parametrize over `(body, side_effect, ok, value, error_part)`:
   - `{"state": "configured", "languages": ["python", "actions"]}` → `True`, `"python, actions"`, no `error` key
   - `{"state": "configured", "languages": []}` → `True`, `"no languages"`
   - `{"state": "not-configured"}` → `False`, `"not configured"`, no `error` key
   - `GithubException(403, …, {})`, `(404, …)`, `(503, …)` → `None`, `"not accessible"`, `"HTTP 403"` / `"HTTP 404"` / `"HTTP 503"`
   - `make_retry_error(503)` → `None`, `"network error"`
   - `GithubException(403, {"message": "x"}, {"X-RateLimit-Remaining": "0"})` → `None`, `"rate limit"`
   - `ConnectionError("boom")` → `None`, `"network error: boom"`
   - bodies `[]`, `None`, `{}`, `{"state": "weird"}`, `{"state": "configured"}`,
     `{"state": "configured", "languages": "python"}`,
     `{"state": "configured", "languages": ["python", 1]}` → `None`, `"unexpected response"`
   - All results: `severity == "warning"`.

Test docstrings say what is checked, not which issue changed it. Update the module
docstring ("pure classifier functions") only if it no longer fits.

## Checks

pylint, pytest (`-n auto`), mypy, lint-imports pass. Existing tests that set one
`side_effect` on `requestJsonAndCheck` (`test_code_scanning_alerts_probe`) still pass.
