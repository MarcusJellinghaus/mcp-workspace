# Step 1 — Rewrite "Code quality checks" in `.claude/CLAUDE.md`

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_1.md`). Implement this step:
> replace the "Code quality checks" section of `.claude/CLAUDE.md` with the text under
> **Target text** below, check the preconditions first, then run the verification calls listed
> under **Checks**. Change no other file. Produce one commit.

## WHERE

- `.claude/CLAUDE.md` — the block from the heading `## Code quality checks` up to (not including)
  `## Scratch probes`. Nothing else in the file changes.

## WHAT

Docs only — no functions, signatures or data structures. TDD does not apply: there is no code to
test. The verification under **Checks** runs the new recipes so their marker expressions and
example path are proven valid (`--strict-markers` rejects unknown markers).

## Preconditions

- `.claude/CLAUDE.md` contains `## Code quality checks` followed later by `## Scratch probes`.
  If not → write one line to `pr_info/.blocked.txt` and stop.
- `tests/toolset/test_git_commit.py` exists and holds both unmarked unit tests
  (`TestGitCommitUnit`) and `@pytest.mark.git_integration` tests (`TestGitCommitIntegration`).
  If not → write one line to `pr_info/.blocked.txt` and stop.
- `pyproject.toml` `[tool.pytest.ini_options]` registers exactly `git_integration` and
  `github_integration` as markers ending in `integration`. If another one exists → write one line
  to `pr_info/.blocked.txt` and stop.

## HOW

Replace the whole old section (the per-change block with pylint, "Pytest: always use
`extra_args: ["-n", "auto"]`", the performance line and the `--tb=short` debugging hint) with the
target text, verbatim. Use `mcp__mcp-workspace__edit_file`.

## ALGORITHM

```
read .claude/CLAUDE.md
check preconditions
old = text from "## Code quality checks" up to "## Scratch probes" (exclusive)
replace old with Target text (keep one blank line before "## Scratch probes")
run Checks; format; commit .claude/CLAUDE.md only
```

## Target text

````markdown
## Code quality checks

After making code changes, run:

```
mcp__mcp-tools-py__run_mypy_check
mcp__mcp-tools-py__run_ruff_check
mcp__mcp-tools-py__run_pytest_check
```

All checks must pass before proceeding.

**Pylint:** not run per change. It runs in the `implement_final` gate, in `mcp-coder rebase` and in CI. Run `mcp__mcp-tools-py__run_pylint_check` only when one of these reports a pylint finding, or when the issue or the user asks for it. A check list in a plan step or tracker sub-task does not count as asking.

**Ruff:** use `mcp__mcp-tools-py__run_ruff_check`. Do not call `ruff` directly.

**Pytest:** while working, run only the tests of the modules you changed: relative test-file paths in `extra_args`, plus the unit filter (an absolute path is ignored and the whole suite runs; a path without the filter also runs that file's integration tests). Run the full unit suite once, before you finish — in an implement step, before completing the step, with its "Quality checks" sub-task. If that run fails, fix and re-run only the failed tests and the changed modules' tests, not the full suite again. Misses are caught later: in implement steps by the `implement_final` gate (`test@quick`), elsewhere by CI, which runs both integration groups on every push (the GitHub ones when its secrets are set).

If a changed module's tests carry an integration marker, run them with that marker only when they need nothing but local tools (`git_integration`). Run `github_integration` tests only when the change is about the GitHub API code or the issue asks. Many test files mix unit and `git_integration` tests: run such a file twice with the same path, once with the unit filter and once with `markers=["git_integration"]`.

The unit filter excludes every marker ending in `integration`, as the `implement_final` gate's `test@quick` does. Pass it via `markers=`; don't also pass `-m` in `extra_args` (it is dropped). `-n auto` and `--tb=short` are already in `addopts`.

```python
# Targeted: tests of the changed modules (relative paths)
mcp__mcp-tools-py__run_pytest_check(markers=["not git_integration and not github_integration"], extra_args=["tests/toolset/test_git_commit.py"])

# Full unit suite (once, before you finish)
mcp__mcp-tools-py__run_pytest_check(markers=["not git_integration and not github_integration"])

# Specific integration tests
mcp__mcp-tools-py__run_pytest_check(markers=["git_integration"])
mcp__mcp-tools-py__run_pytest_check(markers=["github_integration"])
```

Markers: `git_integration`, `github_integration`, `performance`. Register a new marker in `pyproject.toml` (`--strict-markers`). A new integration marker must end in `integration`; add it to the unit filter above, this line, the `unit-tests` job in `.github/workflows/ci.yml`, `GROUP_MARKERS` in `tests/_guards.py` and `tests/README.md`.

**Performance tests** skip themselves under xdist. Run them only when startup or performance-sensitive code changes, as a second, serial pytest call: `run_pytest_check(markers=["performance"], extra_args=["-n", "0"])`.

When debugging test failures, add `"-v", "-s"` to extra_args.
````

## DATA

None.

## Checks

No Python changes → no mypy, ruff or pylint run needed. Run the new recipes once to prove them:

1. `run_pytest_check(markers=["not git_integration and not github_integration"], extra_args=["tests/toolset/test_git_commit.py"])` → passes, runs `TestGitCommitUnit` tests only.
2. `run_pytest_check(markers=["git_integration"], extra_args=["tests/toolset/test_git_commit.py"])` → passes, runs `TestGitCommitIntegration` tests only.
3. Full unit suite: `run_pytest_check(markers=["not git_integration and not github_integration"])` → passes.

Then review the diff (`mcp__mcp-workspace__git`, `diff`) against the issue's Done-when:

- per-change block lists mypy, ruff, pytest — no pylint;
- pytest rule, pylint rule, recipes and Markers line are present;
- no recipe or instruction passes `-n auto` or `--tb=short` (only the `addopts` note mentions them);
- only `.claude/CLAUDE.md` changed.

## Commit

Run `mcp__mcp-tools-py__run_format_code`, then `mcp__mcp-workspace__git_commit` with
`paths=[".claude/CLAUDE.md"]`. Message:

```
docs(claude): unit-only pytest recipe, no per-change pylint (#471)
```
