# Step 2 — Docs and release notes

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md`
> exactly. Documentation only; no code or test changes. Produce one commit.

## WHERE

- `docs/verify.md`
- `docs/release-notes.md`

## WHAT

### `docs/verify.md`

- `### GITHUB SECURITY`, CodeQL bullet:
  "`[ERR]` when default setup is not configured and no such step exists." →
  "`[WARN]` when …".
- `## Exit codes` table, row `1`:
  "a failed GIT or GITHUB check" → "a failed error-severity GIT or GITHUB check".
- Below the table, one sentence:
  "`[ERR]` marks a failed error-severity check; `[WARN]` marks a failed
  warning-severity check or one that could not be verified."
- Leave FILE ACCESS and the CI section unchanged (those rows are error severity).

### `docs/release-notes.md`

New entry at the top, same format as the existing ones
(`## Next minor release — <topic> (#<issue>)`, short bullets):

```markdown
## Next minor release — verify: [WARN] for failed warning-severity rows (#498)

- GIT, GITHUB and GITHUB SECURITY show `[WARN]`, not `[ERR]`, for a failed warning-severity check (e.g. signing consistency, branch protection, permissions, network / proxy, CodeQL). `[ERR]` now always means a failed error-severity check, which fails the run.
- With the GitHub host unreachable, GITHUB shows only `[WARN]` rows (`Network / proxy`, `Authenticated user`, `Repo accessible`).
- Exit codes are unchanged.
```

Leave all older entries as they are (including the `upload-sarif` → `[ERR]` entry).

## HOW / ALGORITHM / DATA

Not applicable — text edits only.
