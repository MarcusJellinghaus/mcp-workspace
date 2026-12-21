# Step 2 — Extend the integration-marker rule in `.claude/CLAUDE.md`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md` only.
> Append the `external-markers` clause to the integration-marker rule in
> `.claude/CLAUDE.md` exactly as specified. Change nothing else. Run the
> project's required checks, then make one commit.

## WHERE

- `.claude/CLAUDE.md`, section "Code quality checks", the line starting with
  `Markers: \`git_integration\`, \`github_integration\`, \`performance\``.

## WHAT

Current line ends with:

```
... the `unit-tests` job in `ci.yml`, `GROUP_MARKERS` in `tests/_guards.py` and `tests/README.md`.
```

Change the ending to:

```
... the `unit-tests` job in `ci.yml`, `GROUP_MARKERS` in `tests/_guards.py` and `tests/README.md`; one that needs an external service also goes into `external-markers` in `pyproject.toml`.
```

No functions, signatures or Python code.

## HOW

- Edit only that sentence and keep the rest of the line unchanged.
- Precondition: the line above exists in `.claude/CLAUDE.md`. If it does not,
  write one line to `pr_info/.blocked.txt` and stop.

## ALGORITHM

None (documentation edit).

## DATA

None.

## Tests

None: documentation-only change.

## Commit

`docs(claude): require external-markers for external-service markers (#513)`
