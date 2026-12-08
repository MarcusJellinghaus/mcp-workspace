# Summary — #471 Fast unit-test recipe: exclude git/GitHub integration tests during development

## Goal

Cut pytest time in LLM sessions. Today `.claude/CLAUDE.md` tells agents to run the whole suite
(including `git_integration` and `github_integration`) after every change, and to run pylint per
change. The new "Code quality checks" section tells them to:

- run mypy, ruff and pytest per change — no pylint;
- while working, run only the changed modules' tests, unit-filtered, plus their `git_integration`
  tests; `github_integration` only when the change is about the GitHub API code or the issue asks;
- run the full unit suite once, before finishing;
- run pylint only when a gate or CI reports a finding, or the issue/user asks.

## Architectural / design changes

None to code. This is an instruction change for agents:

- **Unit suite definition** lives in `.claude/CLAUDE.md`: every registered marker ending in
  `integration` is excluded (`not git_integration and not github_integration`) — the same rule
  mcp-tools-py's `test@quick` applies in the `implement_final` gate.
- **One call form:** markers always go through `run_pytest_check(markers=[...])`, never `-m` in
  `extra_args` (mcp-tools-py drops it). `-n auto` and `--tb=short` come from `addopts` and are no
  longer passed.
- **Wording** follows the "Code quality checks" section of mcp_coder's `.claude/CLAUDE.md`
  (MarcusJellinghaus/mcp_coder#1650, #1654), with this repo's markers and performance call, so
  both repos keep the same text.
- Marker names stay hand-copied in: the CLAUDE.md unit filter and Markers line,
  `.github/workflows/ci.yml` (`unit-tests` job), `tests/_guards.py` (`GROUP_MARKERS`),
  `tests/README.md`. No marker is added, so none of the other copies change.

## Files

| File | Change |
|------|--------|
| `.claude/CLAUDE.md` | Modify: rewrite the "Code quality checks" section only |

No files or folders are created besides these plan files. No Python, test, CI, toolkit or
binding changes.

## Out of scope (per issue)

`.claude/settings.local.json` (protected), `.claude/knowledge_base/python.md`,
`docs/processes-prompts/refactoring-guide.md`, `tests/README.md` "Running Tests",
`tools/pytest_check.bat`, `tools/run_all_checks.sh`, `tools/get_pytest_performance_stats.bat`,
`pytest-timeout = 2400`, the rebase prompt's `markers=`, the "Scratch probes" recipe,
`run_pylint_check` in agent/skill `allowed-tools` frontmatter (pylint stays allowed on request).

## Steps

1. [step_1.md](./step_1.md) — rewrite "Code quality checks" in `.claude/CLAUDE.md` and verify
   the new recipes run.
