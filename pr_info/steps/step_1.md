# Step 1 — Row marker follows severity

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md`
> exactly. Write/adjust the tests first, then the implementation. Run the
> project's checks; all must pass. Produce one commit.

## WHERE

- `src/mcp_workspace/cli/verify_formatting.py`
- `src/mcp_workspace/github_operations/security_rows.py` (docstring only)
- `tests/cli/verify_test_helpers.py`
- `tests/cli/test_verify_formatting.py`
- `tests/cli/test_verify_formatting_github.py`
- `tests/github_operations/test_security_rows.py`
- `tests/github_operations/test_verification.py`

## WHAT

```python
# verify_formatting.py
def _marker(ok: bool | None, severity: str | None, symbols: dict[str, str]) -> str:
    """Return the row marker: a failed warning-severity check is a warning."""

# tests/cli/verify_test_helpers.py
def err_labels(lines: Sequence[Line]) -> set[str]:
    """Labels of the rows rendered with the failure marker."""

def failed_error_labels(result: Mapping[str, Any]) -> set[str]:
    """Labels of the ok=False, severity="error" entries of a verify result."""
```

## HOW

- In `_format_section`, replace both inline `if ok is True / elif ok is False /
  else` blocks (branch-protection child and top-level row) with
  `symbol = _marker(ok, entry.get("severity"), symbols)`.
- Nothing else in `_format_section` changes (error suffix, `install_hint`,
  `strict_mode`, permissions header). `format_file_access_section` is unchanged.
- `security_rows._combine_codeql` docstring: "``[ERR]`` needs the probe to
  confirm …" → "``[WARN]`` (failed) needs the probe to confirm …".
  `_map_security_row` is unchanged.
- Test helpers: `Row` is a `NamedTuple(label, marker, value, indent, wrap)`
  from `mcp_coder_utils.verify_render`; `failed_error_labels` maps keys through
  `_LABEL_MAP` (import from `mcp_workspace.cli.verify_formatting`).

## ALGORITHM

```
_marker(ok, severity, symbols):
    if ok is True:  return symbols["success"]
    if ok is False and severity != "warning": return symbols["failure"]
    return symbols["warning"]          # ok None, or failed warning-severity

err_labels(lines):        {l.label for l in lines if isinstance(l, Row) and l.marker == SYMBOLS["failure"]}
failed_error_labels(r):   {_LABEL_MAP.get(k, k) for k, e in r.items()
                           if isinstance(e, dict) and e.get("ok") is False and e.get("severity") == "error"}
```

## Tests (write first)

### `tests/cli/test_verify_formatting.py`

- New `TestFormatSection.test_failed_entry_marker_by_severity`, parametrised:
  - `"error"` → `[ERR]`; `"warning"` → `[WARN]`; no `severity` key → `[ERR]`
    (explicit no-severity fallback).
  - Entry: `{"ok": False, "value": "missing", "error": "why", [severity]}` under
    `git_repo`; expected `row("Repository", marker, "missing (why)")` — the
    error suffix is shown for both markers.
- New `test_git_section_err_rows_are_error_severity`, parametrised over
  `commit_gpgsign` in `(True, False)`. Result built from real builders in
  `mcp_workspace.git_operations._signing_helpers`:
  - `user_identity`: `build_user_identity_result(None, None)`
  - `signing_consistency`: `build_signing_consistency_result({"commit.gpgsign": True, "rebase.gpgSign": False, "tag.gpgsign": False})`
  - `signing_format`: `classify_signing_format("bogus")[1]`
  - `signing_key`: `build_signing_key_result(None, commit_gpgsign)`

  Assert `err_labels(format_git_section(result, SYMBOLS)) == failed_error_labels(result)`,
  and that `"Signing consistency"` is not in `err_labels(...)`.
  `"Signing key"` is in the `[ERR]` set only when `commit_gpgsign` is True.
- Existing tests stay unchanged (their failing fixtures have no severity →
  `[ERR]` fallback).

### `tests/cli/test_verify_formatting_github.py`

Fixtures modelling warning rows get `"severity": "warning"` and expect `[WARN]`:

- `TestBranchProtectionNesting::test_children_suppressed_when_parent_fails` → `[WARN]`.
- `TestGitHubLabelMappings::test_renders_github_labels`: `network_proxy` → `[WARN]`.
- `TestAutoDeleteBranches::test_value_cases`: both `ok=False` cases → `[WARN]`
  (value incl. error suffix unchanged).
- `TestAutoDeleteBranches::test_renders_when_branch_protection_failed`: add
  severity to the `branch_protection` fixture; assertion unchanged.
- `TestApiBaseUrlRendering`: case `fallback-severity-warning-renders-err` →
  expect `[WARN]`, id `fallback-severity-warning-renders-warn`.
- `TestPermissionProbes::test_one_missing` and `test_repo_inaccessible`:
  failed `perm_*` rows → `[WARN]`; update docstrings.
- `TestGitHubSecuritySection::test_security_labels_render`:
  `secret_scanning_push_protection` → `[WARN]`.

New tests:

- `TestBranchProtectionNesting::test_failed_warning_child_renders_warn`:
  parent `{"ok": True, ...}`, child `require_pull_request`
  `{"ok": False, "value": "not required", "severity": "warning"}` →
  `row("Require pull request", "[WARN]", "not required", indent=4)` in output.
- `test_github_section_err_rows_are_error_severity`, parametrised over two
  results built from real producers:
  1. `_rows_from_facts(ProtectionFacts(protected=True, require_pr=False, checks_required=None, force_push_blocked=False), "main protected", reason=None, error="")`
     plus `perm_workflows_read` / `perm_issues_read` from
     `_classify_permission_response(name, 403 / 404, url, None)`.
  2. `_protection_rows(False, "not configured", "no branch protection")` plus
     `run_permission_probes(MagicMock(), None, protection_outcome=None)`.

  Assert `err_labels(format_github_section(result, SYMBOLS)) == failed_error_labels(result)`
  (both are empty here: these producers only emit warning rows).
  Imports: `_rows_from_facts`, `_protection_rows` from
  `mcp_workspace.github_operations.verification`; `ProtectionFacts` from
  `mcp_workspace.github_operations._ruleset_protection`;
  `run_permission_probes`, `_classify_permission_response` from
  `mcp_workspace.github_operations._permission_probes`.

### `tests/github_operations/test_verification.py`

- New `TestNetworkProbeUnreachableNoProxy::test_formatted_section_has_no_err`
  (GitHub host unreachable; `verify_github` builds these rows inline, so the
  real producer is `verify_github` itself):
  - `result, _, _ = _run_short_circuit(tmp_path, tcp_probe="timeout", proxy_applies=False)`
    (existing helper in this file);
  - `lines = format_github_section(result, SYMBOLS)`;
  - assert `"[ERR]"` not in `render(lines)`;
  - assert `[WARN]` on the `Network / proxy`, `Authenticated user` and
    `Repo accessible` rows;
  - assert `err_labels(lines) == failed_error_labels(result)`.
  - Imports: `format_github_section` from `mcp_workspace.cli.verify_formatting`;
    `SYMBOLS`, `render`, `err_labels`, `failed_error_labels` from
    `tests.cli.verify_test_helpers`.

### `tests/github_operations/test_security_rows.py`

- `TestRealProbeCodeScanning`: `403` case → `[WARN]`.
- `TestRealProbeCodeql::test_upload_sarif_only_is_err` → rename
  `test_upload_sarif_only_is_warn`, assert `[WARN]`.
- New `test_security_section_never_err`, parametrised over the code-scanning
  outcome `effect` in `None`, `GithubException(403, …)`,
  `GithubException(404, …)`, `ConnectionError("boom")`, plus a `"no-token"`
  case (ids `200`, `403`, `404`, `error`, `no-token`). In the test body:
  `repo = None` for `no-token`, else `_make_repo(code_scanning_effect=effect)`
  (default setup off, no workflow → the CodeQL row fails);
  `assert "[ERR]" not in _render(tmp_path, repo)`.

## DATA

- `_marker` returns one of `symbols["success" | "failure" | "warning"]`.
- `err_labels` / `failed_error_labels` return `set[str]` of row labels.
- No change to any `CheckResult` or result dict.
