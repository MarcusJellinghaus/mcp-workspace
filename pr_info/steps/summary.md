# Summary — verify: CodeQL row checks default setup and ignores upload-sarif (#426)

## Problem

The GITHUB SECURITY `CodeQL workflow` row only scans `.github/workflows/*.yml|*.yaml`
for a step whose `uses:` starts with `github/codeql-action`:

- **False `[ERR]`:** CodeQL *default setup* has no workflow file.
- **False `[OK]`:** `github/codeql-action/upload-sarif` (used by Scorecard) matches the prefix.

## Design changes

1. **New probe, new API key.** `verify_github_security` (`_security_probes.py`) gains a
   sixth key, `codeql_default_setup`, last in `_SECURITY_KEYS` and in the return dict.
   It comes from a new helper `_probe_default_setup(repo)` that calls
   `GET {repo.url}/code-scanning/default-setup`. The repo-unresolvable branch gives it
   `"not checked"` like the other keys. This is an additive public API change
   (`verify_github_security` is in `__all__`).
2. **Probe result** (same `CheckResult` shape, no new field):
   - 200 + `state == "configured"` + `languages` a list of str → `ok=True`,
     `value` = languages joined with `", "`, or `"no languages"`.
   - 200 + `state == "not-configured"` → `ok=False`, `value="not configured"`.
   - Anything else → `ok=None`, `value="not accessible"`, `error` set to:
     the `format_rate_limit_error` message → else `HTTP <status>` for a
     `GithubException` → else `network error: <exc>` (includes a 5xx `RetryError`,
     and an invalid-JSON body starting with `{` or `[`, which PyGithub raises on). A
     body of the wrong shape (not a dict, missing/unknown `state`, bad `languages`,
     empty body from a non-200 status below 400, or any other non-JSON body, which
     PyGithub returns as `{"data": ...}`) → `unexpected response`. Both give `ok=None`. The shape check uses
     `isinstance` inside the `try`, so no exception escapes.
   - The existing `_classify_code_scanning_alerts` is **not** reused (it maps 403/404 to `ok=False`).
3. **Stricter workflow scan** (`security_rows.py`, which stays the only `yaml` importer):
   a step matches only when the part of `uses:` before `@` is exactly
   `github/codeql-action/init` or `github/codeql-action/analyze`. Job-level `uses:` stays
   ignored. `_check_codeql_workflow` → `_find_codeql_workflow(project_dir) -> str | None`
   (returns the matching filename), since its old `ok=False` value is no longer shown.
4. **One combined row.** A small pure helper
   `_combine_codeql(default_setup, workflow_file) -> CheckResult` implements:

   | `codeql_default_setup` | matching workflow | Row |
   |---|---|---|
   | `ok=True` | any | `[OK]` `default setup (<value>)` |
   | `ok=False` | yes | `[OK]` `found in <file>` |
   | `ok=False` | no | `[ERR]` `no default setup and no CodeQL analyze workflow` |
   | `ok=None` | yes | `[OK]` `found in <file>` |
   | `ok=None` | no | `[WARN]` via `_map_security_row` → `not accessible (<reason>)` |

   The row key is renamed `codeql_workflow` → **`codeql`**, label **`CodeQL`**
   (`_LABEL_MAP`). It keeps its position between `secret_scanning_push_protection` and
   `code_scanning_alerts`. The section keeps seven rows. Every row keeps
   `severity="warning"` (exit-neutral).

## Files

| File | Change |
|---|---|
| `src/mcp_workspace/github_operations/_security_probes.py` | `_SECURITY_KEYS` + `codeql_default_setup`; new `_probe_default_setup`; return dict; docstrings |
| `src/mcp_workspace/github_operations/security_rows.py` | `_CODEQL_ANALYSIS_ACTIONS`; `_workflow_uses_codeql` match; `_find_codeql_workflow`; new `_combine_codeql`; key `codeql`; docstrings |
| `src/mcp_workspace/cli/verify_formatting.py` | `_LABEL_MAP`: `"codeql": "CodeQL"` (replaces `codeql_workflow`) |
| `tests/github_operations/test_security_probes.py` | key order; URL-dispatching `_make_repo`; request-shape tests by URL; new `TestProbeDefaultSetup` |
| `tests/github_operations/test_security_rows.py` | `TestFindCodeqlWorkflow`; new `TestCombineCodeql`; key order; URL-dispatching `_make_repo`; new `TestRealProbeCodeql`; unresolvable labels |
| `tests/cli/test_verify_formatting_github.py` | security section key/label |
| `tests/cli/test_verify.py` | `_SECURITY_API_KEYS`, `_security_api` docstring, inline label list |
| `docs/verify.md` | CodeQL row and permission |
| `docs/release-notes.md` | new `## Next minor release — … (#426)` section |

No new modules or folders. `docs/ARCHITECTURE.md` is unchanged: its `yaml` row
("Local dependabot / CodeQL workflow checks") stays true. `.importlinter` is unchanged.

## Steps

1. [step_1.md](step_1.md) — default-setup probe in `verify_github_security`.
2. [step_2.md](step_2.md) — stricter workflow scan and combined `CodeQL` row.
3. [step_3.md](step_3.md) — docs (`verify.md`, release notes).
