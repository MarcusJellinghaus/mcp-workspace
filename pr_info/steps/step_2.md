# Step 2 — Stricter workflow scan and combined `CodeQL` row

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_2.md`)
> only. Step 1 is done: `verify_github_security` returns `codeql_default_setup`.
> If `_SECURITY_KEYS` in `src/mcp_workspace/github_operations/_security_probes.py` does
> not end with `"codeql_default_setup"`, write one line to `pr_info/.blocked.txt` and stop.
> Follow TDD: update and add the tests first, then the implementation. Follow the
> repo's `.claude/CLAUDE.md` (MCP tools only; pytest with `extra_args=["-n", "auto"]`).
> Run pylint, pytest, mypy and lint-imports; all must pass. Run `run_format_code`, then
> make exactly one commit with `git_commit` (explicit `paths`).

## WHERE

- `src/mcp_workspace/github_operations/security_rows.py`
- `src/mcp_workspace/cli/verify_formatting.py`
- `tests/github_operations/test_security_rows.py`
- `tests/cli/test_verify_formatting_github.py`
- `tests/cli/test_verify.py`

## WHAT

```python
_CODEQL_ANALYSIS_ACTIONS = frozenset(
    {"github/codeql-action/init", "github/codeql-action/analyze"}
)  # replaces _CODEQL_ACTION_PREFIX

def _workflow_uses_codeql(path: Path) -> bool: ...          # match changed only
def _find_codeql_workflow(project_dir: Path) -> str | None: ...  # replaces _check_codeql_workflow
def _combine_codeql(
    default_setup: CheckResult, workflow_file: str | None
) -> CheckResult: ...
```

`verify_formatting.py`, `_LABEL_MAP`: replace `"codeql_workflow": "CodeQL workflow"`
with `"codeql": "CodeQL"`, in the same place.

## HOW

- `_workflow_uses_codeql`: change only the match to
  `isinstance(uses, str) and uses.split("@", 1)[0] in _CODEQL_ANALYSIS_ACTIONS`.
  It still reads only `jobs.<job>.steps[].uses`, so job-level `uses:` stays ignored.
  Docstring: "uses github/codeql-action/init or /analyze".
- `_find_codeql_workflow`: same loop as the old `_check_codeql_workflow` (sorted
  `*.yml` / `*.yaml` names in `.github/workflows`). Returns the first matching filename,
  or `None`.
- `github_security_rows`: replace the `"codeql_workflow"` entry, in the same position, with
  `"codeql": _combine_codeql(api["codeql_default_setup"], _find_codeql_workflow(project_dir))`.
- Docstrings:
  - Module: two local YAML checks (Dependabot config, CodeQL workflow scan) plus the
    API-backed results of `verify_github_security`; the CodeQL row combines the
    default-setup probe with the workflow scan.
  - `github_security_rows`: five probe keys map straight to rows through
    `_map_security_row`; `codeql_default_setup` feeds the combined `codeql` row. The
    `Returns:` key list says `codeql`.

## ALGORITHM — `_combine_codeql`

```
if default_setup["ok"] is True:
    return CheckResult(ok=True, value=f"default setup ({default_setup['value']})", severity="warning")
if workflow_file is not None:
    return CheckResult(ok=True, value=f"found in {workflow_file}", severity="warning")
if default_setup["ok"] is False:
    return CheckResult(ok=False, value="no default setup and no CodeQL analyze workflow", severity="warning")
return _map_security_row("codeql_default_setup", default_setup)  # ok=None -> "not accessible (<reason>)"
```

The `[ERR]` result is built fresh, with no `error` key. The `[WARN]` reason ends up in
`value`, because the formatter doesn't append `error` to `ok=None` rows.
`_map_security_row` also rewrites `"not checked"` → `"not accessible"`.

## DATA

`github_security_rows` returns, in order: `dependabot_config`, `dependabot_alerts`,
`dependabot_security_updates`, `secret_scanning`, `secret_scanning_push_protection`,
`codeql`, `code_scanning_alerts`. That is seven rows, all `severity="warning"`.

## Tests (write first)

### `tests/github_operations/test_security_rows.py`

1. Imports: `_find_codeql_workflow`, `_combine_codeql` (drop `_check_codeql_workflow`).
2. Rename `TestCheckCodeqlWorkflow` → `TestFindCodeqlWorkflow`. Existing cases change
   from `ok is False` / `value == "found in X"` to `is None` / `== "X"`. New cases:
   - `github/codeql-action/upload-sarif@v4` only → `None`
   - `github/codeql-action/init@v3` → filename
   - `github/codeql-action/autobuild@v3` and bare `github/codeql-action@v3` → `None`
   - job-level `jobs: x: uses: github/codeql-action/analyze@v3` (no steps) → `None`
3. New `TestCombineCodeql`, one parametrized test over the five rows of the summary table,
   plus `_check(None, "not checked", error="repository not accessible")` with no workflow →
   `None`, `"not accessible (repository not accessible)"`. Inputs use the existing
   `_check(...)` helper. Assert `ok`, `value`, and `severity == "warning"`. For the `[ERR]`
   case, also assert there is no `"error"` key.
4. `TestGithubSecurityRows.test_key_order`: add `"codeql_default_setup"` to the `api` keys.
   Expected list has `"codeql"` in place of `"codeql_workflow"`.
5. Module `_make_repo`: change it to
   `_make_repo(code_scanning_effect=None, default_setup=..., default_setup_effect=None)`,
   with a URL-dispatching `requestJsonAndCheck.side_effect`. A URL ending in
   `/code-scanning/default-setup` raises `default_setup_effect` or returns
   `({}, default_setup)`. Any other URL raises `code_scanning_effect` or returns `({}, [])`.
   Default `default_setup = {"state": "not-configured"}`. `TestRealProbeCodeScanning`
   passes its effect as `code_scanning_effect`.
6. New `TestRealProbeCodeql` (renders through the real probe with `_render` / `_line(output, "CodeQL")`):
   - default setup `configured` (`["python"]`), no workflow → `[OK]`, `default setup (python)`
   - workflow with only `upload-sarif`, `not-configured` → `[ERR]`, `no default setup and no CodeQL analyze workflow`
   - workflow with `codeql-action/analyze`, `default_setup_effect=GithubException(403, …)` → `[OK]`, `found in <file>`
   - no workflow, `default_setup_effect=GithubException(403, …)` → `[WARN]`, `not accessible (HTTP 403)`
7. `TestRealProbeRepoUnresolvable`: add `"CodeQL"` to the label tuple. `tmp_path` has no
   workflows, so it reads `not accessible (repository not accessible)`. Reword the
   docstring: every API-backed row, CodeQL included, renders as not accessible.

### `tests/cli/test_verify_formatting_github.py`

`TestGitHubSecuritySection.test_security_labels_render`: key `"codeql"`, value
`"found in codeql.yml"`. Expected row `row("CodeQL", "[OK]", "found in codeql.yml")`,
built with the existing `row()` helper.

### `tests/cli/test_verify.py`

- `_SECURITY_API_KEYS`: add `"codeql_default_setup"` last. `_SECURITY_API_LABELS` stays.
- `_security_api` docstring: "Every API probe result, each a copy of ``row``."
- `test_section_renders_all_rows`: `"CodeQL workflow"` → `"CodeQL"`.

## Checks

Run pylint, pytest (`-n auto`), mypy and lint-imports; all must pass. Search `src/` and
`tests/` for `codeql_workflow`, the old row label (the string literal `"CodeQL workflow"`
or `row("CodeQL workflow"`), `_check_codeql_workflow` and `_CODEQL_ACTION_PREFIX`; none
may remain. Prose such as "CodeQL workflow scan" in docstrings is fine.
