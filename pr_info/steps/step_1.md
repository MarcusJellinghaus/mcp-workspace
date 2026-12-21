# Step 1 — Add `external-markers` to `pyproject.toml`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` only.
> Add the `[tool.mcp-coder.toolkit.mcp-tools-py]` table with `external-markers`
> to `pyproject.toml` exactly as specified. Change nothing else. Run the
> project's required checks, then make one commit.

## WHERE

- `pyproject.toml`, directly after the existing `[tool.mcp-coder.toolkit]` table:

  ```toml
  [tool.mcp-coder.toolkit]
  toolkit = "mcp-tools-py"
  ```

## WHAT

Insert a new table after it, separated by one blank line:

```toml
[tool.mcp-coder.toolkit.mcp-tools-py]
# Needs a GitHub token; run by the CI github-integration-tests job.
external-markers = ["github_integration"]
```

No functions, signatures or Python code.

## HOW

- The mcp-coder toolkit (mcp-tools-py) reads this table and turns each entry into a
  `not <name>` filter on every `test@unattended` group.
- Do **not** put the key into the existing `[tool.mcp-tools-py]` table. The
  toolkit does not read it there.
- Precondition: `github_integration` is registered in
  `[tool.pytest.ini_options] markers`. If it is not, write one line to
  `pr_info/.blocked.txt` and stop.

## ALGORITHM

None (static configuration).

## DATA

- `external-markers`: TOML array of bare marker-name strings, exactly
  `["github_integration"]`. No `not` prefix, no expressions, no other names.

## Tests

No new test: this is configuration with no code path in this repo. The existing
unit suite run confirms that `pyproject.toml` still parses and pytest config is
intact.

## Commit

`test(config): list github_integration as an external marker (#513)`
