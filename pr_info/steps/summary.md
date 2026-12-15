# Summary — verify formatting: `[WARN]`, not `[ERR]`, for failed warning-severity rows (#498)

## Problem

`cli/verify_formatting.py::_format_section` picks the row marker from `ok` alone,
so a failed **warning-severity** check prints `[ERR]` while `overall_ok` (and the
`mcp-workspace verify` exit code) only counts **error-severity** checks.
mcp_coder#1885 makes "an `[ERR]` row ⇔ exit 1" a contract, so the marker must
follow severity.

## Design change

One marker rule, in one helper, used for every row of GIT, GITHUB and GITHUB
SECURITY (top-level rows and branch-protection children):

| `ok`    | `severity`            | marker               |
|---------|-----------------------|----------------------|
| `True`  | any                   | `symbols["success"]` |
| `False` | `"warning"`           | `symbols["warning"]` |
| `False` | `"error"` or missing  | `symbols["failure"]` |
| `None`  | any                   | `symbols["warning"]` |

- New private helper `_marker(ok, severity, symbols) -> str` in
  `verify_formatting.py`; the two inline `if/elif/else` marker blocks in
  `_format_section` are replaced by calls to it.
- Unchanged: the error-suffix conditions, the `install_hint` condition, the
  `strict_mode` row, `format_file_access_section` (all its rows are
  `severity: "error"`), `overall_ok` computation, exit codes.
- Resulting invariant: every `[ERR]` row is an `ok=False`, error-severity check,
  which by definition makes `overall_ok` false. The reverse direction holds only
  because no error-severity row uses `ok=None` — new error-severity rows must not.
- GITHUB SECURITY: all rows are warning severity, so it never prints `[ERR]`.
- Missing severity keeps `[ERR]` (real producers always set it; both
  `CheckResult` TypedDicts require it).
- `security_rows._map_security_row`: unchanged. Its docstring is already
  accurate (it does not mention `[ERR]`); the code-scanning 404 demotion stays.
  The stale `[ERR]` wording is in `_combine_codeql`'s docstring, which is fixed.

Visible effects: failed warning rows (signing consistency, branch protection,
auto-delete, permissions, API base URL fallback, network/proxy, "skipped — host
unreachable", all GITHUB SECURITY rows incl. CodeQL) show `[WARN]`.

## Test approach (KISS)

- Existing fixtures that model warning rows get `"severity": "warning"` and
  expect `[WARN]`; fixtures for error rows stay as they are.
- One parametrised test pins the marker by severity, including the
  no-severity fallback.
- One invariant test per section on output of the **real producers**
  (no hand-built dicts):
  - GIT: `_signing_helpers` builders;
  - GITHUB: `_rows_from_facts`, `_protection_rows`, `run_permission_probes`,
    `_classify_permission_response`; plus `verify_github` with the GitHub
    host unreachable (only `[WARN]` rows);
  - GITHUB SECURITY: `github_security_rows` through the real probe
    (`_render` / `_make_repo`), asserting no `[ERR]` for any probe outcome.
- Two shared test helpers in `tests/cli/verify_test_helpers.py`:
  `err_labels(lines)` and `failed_error_labels(result)`.

## Files

Modified:

- `src/mcp_workspace/cli/verify_formatting.py` — `_marker` helper, used in `_format_section`
- `src/mcp_workspace/github_operations/security_rows.py` — `_combine_codeql` docstring
- `tests/cli/verify_test_helpers.py` — `err_labels`, `failed_error_labels`
- `tests/cli/test_verify_formatting.py` — marker-by-severity test, GIT invariant test
- `tests/cli/test_verify_formatting_github.py` — fixture updates, child `[WARN]` test, GITHUB invariant test
- `tests/github_operations/test_security_rows.py` — flipped cases, no-`[ERR]` test
- `tests/github_operations/test_verification.py` — host-unreachable formatted-section test
- `docs/verify.md` — CodeQL marker, exit-code wording, marker meaning
- `docs/release-notes.md` — new entry

Created: none (besides these `pr_info/steps/` files).

## Steps

1. [step_1.md](step_1.md) — marker follows severity: helper, tests, docstring.
2. [step_2.md](step_2.md) — docs and release notes.
