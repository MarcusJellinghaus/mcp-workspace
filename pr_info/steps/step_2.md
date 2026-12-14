# Step 2 — CI pylint runs in parallel

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md` exactly.
> Change only the pylint row of the `push-checks` matrix.

## WHERE

`.github/workflows/ci.yml`: the `push-checks` job's matrix row named `pylint`.

## WHAT

Replace:

```yaml
          - {name: "pylint", cmd: "pylint --version && pylint ./src ./tests"}
```

with:

```yaml
          - {name: "pylint", cmd: "pylint --version && pylint --jobs 0 ./src ./tests"}  # configuration via pyproject.toml; --jobs 0: runners aren't shared
```

## HOW

- The job name, the install steps and the matrix layout stay the same. Matrix row names are required-check names (see the
  `ci.yml` header).
- `--jobs 0` belongs on the command line, not as `jobs` in `[tool.pylint.*]`. mcp-tools-py#333 reads the pylint config, so a
  `jobs` setting there would affect it too.

## ALGORITHM

```
1. locate the pylint row in push-checks
2. insert "--jobs 0" before "./src ./tests"; append the comment
```

## DATA

None.

## Tests

None. No test covers `ci.yml`. CI verifies the change after merge (see the issue's "After merge" section).

## Commit

`ci: run pylint with --jobs 0`
