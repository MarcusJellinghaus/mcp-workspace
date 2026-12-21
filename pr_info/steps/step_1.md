# Step 1 — Add `external-markers` to `pyproject.toml` and document the rule

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md`.
> Add the `[tool.mcp-coder.toolkit.mcp-tools-py]` table with `external-markers`
> to `pyproject.toml`, and append the `external-markers` clause to the
> integration-marker rule in `.claude/CLAUDE.md`, exactly as specified. Change
> nothing else. Run the exit check and the project's required checks, then make
> one commit.

## WHERE

- `pyproject.toml`, directly after the existing `[tool.mcp-coder.toolkit]` table:

  ```toml
  [tool.mcp-coder.toolkit]
  toolkit = "mcp-tools-py"
  ```

- `.claude/CLAUDE.md`, section "Code quality checks", the line starting with
  `Markers: \`git_integration\`, \`github_integration\`, \`performance\``.

## WHAT

### `pyproject.toml`

Insert a new table after `[tool.mcp-coder.toolkit]`, separated by one blank line:

```toml
[tool.mcp-coder.toolkit.mcp-tools-py]
# Needs a GitHub token; run by the CI github-integration-tests job.
external-markers = ["github_integration"]
```

### `.claude/CLAUDE.md`

Current `Markers:` line ends with:

```
... the `unit-tests` job in `ci.yml`, `GROUP_MARKERS` in `tests/_guards.py` and `tests/README.md`.
```

Change the ending to:

```
... the `unit-tests` job in `ci.yml`, `GROUP_MARKERS` in `tests/_guards.py` and `tests/README.md`; one that needs an external service also goes into `external-markers` in `pyproject.toml`.
```

No functions, signatures or Python code in the repo.

## HOW

- The mcp-coder toolkit (mcp-tools-py) reads this table and turns each entry into a
  `not <name>` filter on every `test@unattended` group.
- Do **not** put the key into the existing `[tool.mcp-tools-py]` table. The
  toolkit does not read it there.
- In `.claude/CLAUDE.md`, edit only that sentence and keep the rest of the line
  unchanged.
- Preconditions: `github_integration` is registered in
  `[tool.pytest.ini_options] markers`, and the `Markers:` line above exists in
  `.claude/CLAUDE.md`. If either is missing, write one line to
  `pr_info/.blocked.txt` and stop.

## ALGORITHM

None (static configuration and documentation edit).

## DATA

- `external-markers`: TOML array of bare marker-name strings, exactly
  `["github_integration"]`. No `not` prefix, no expressions, no other names.

## Exit check — `test@unattended` no longer selects `github_integration`

`check_instructions.unattended` (the `test@unattended` group selection) must show
`markers=["not github_integration"]`. Confirm it with a scratch probe that feeds
this repo's table to the installed toolkit:

```python
# .scratch/test_probe_513_external_markers.py
import tomllib
from pathlib import Path

from mcp_tools_py.toolkit import PythonToolkit


def test_unattended_excludes_github_integration() -> None:
    data = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    config = data["tool"]["mcp-coder"]["toolkit"]["mcp-tools-py"]
    assert config == {"external-markers": ["github_integration"]}

    text = PythonToolkit(config).prompt_fragments()["check_instructions.unattended"]
    assert text, "empty fragment: invalid external-markers value"
    assert "not github_integration" in text
    assert "not claude_cli_integration" not in text  # built-in defaults replaced
```

Run it with
`run_pytest_check(extra_args=["-p", "no:cacheprovider", ".scratch/test_probe_513_external_markers.py"])`.
It must pass. Delete the probe file (`delete_this_file`) before committing.

An older mcp-tools-py accepts the config in `PythonToolkit(config)` but ignores
it in `prompt_fragments()`. If the config assertion passes and
`assert "not github_integration" in text` fails, write one line to
`pr_info/.blocked.txt` (installed mcp-tools-py lacks `external-markers`
support; reinstall needed) and stop. Do not change the config and do not commit.

## Tests

No new repo test: this is configuration with no code path in this repo. The exit
check covers the acceptance item; the unit suite run confirms that
`pyproject.toml` still parses and pytest config is intact.

## Commit

`test(config): list github_integration as an external marker (#513)`
