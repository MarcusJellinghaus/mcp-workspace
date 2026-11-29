# Step 3 — Docs: `verify.md` and release notes

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_3.md`)
> only. Steps 1 and 2 are done. If `src/mcp_workspace/cli/verify_formatting.py` has no
> `"codeql": "CodeQL"` label, write one line to `pr_info/.blocked.txt` and stop.
> Docs only, no code changes. Follow the repo's `.claude/CLAUDE.md` writing style
> (short and direct, no filler). Make exactly one commit with `git_commit` (explicit `paths`).

## WHERE

- `docs/verify.md`: section `### GITHUB SECURITY`
- `docs/release-notes.md`: new section at the top
- `docs/ARCHITECTURE.md`: **no change** (the `yaml` row stays true)

## WHAT

### `docs/verify.md`

Keep the first paragraph's meaning ("Informational: never affects the exit code") and
mention CodeQL default setup. Then add a paragraph about the `CodeQL` row:

- `[OK]` when CodeQL default setup is configured (the row lists its languages), or when a
  workflow step uses `github/codeql-action/init` or `github/codeql-action/analyze`.
  `upload-sarif` and other sub-actions don't count, and neither do job-level `uses:`.
- `[ERR]` when default setup is not configured and no such step exists.
- Reading default setup needs **Administration: Read** (fine-grained token), or `repo`
  (`public_repo` for public repositories only) for a classic token. Without that access the
  row falls back to the workflow scan: `[OK]` if a matching step exists, otherwise
  `[WARN] not accessible (<reason>)`.

### `docs/release-notes.md`

Insert above the current first section, in the existing style:

```
## Next minor release — verify CodeQL row checks default setup (#426)

- `verify` GITHUB SECURITY: the `CodeQL workflow` row is now `CodeQL`; its key in `github_security_rows` is `codeql` (was `codeql_workflow`). Same position, still seven rows.
- `verify_github_security` returns a sixth key, `codeql_default_setup` (`GET /repos/{owner}/{repo}/code-scanning/default-setup`): `ok=True` with the languages, `ok=False` `not configured`, or `ok=None` `not accessible`.
- The workflow scan counts only steps whose `uses:` is `github/codeql-action/init` or `github/codeql-action/analyze`; `upload-sarif` no longer counts. The default-setup check needs Administration: Read (classic token: `repo`, or `public_repo`); without it the row falls back to the workflow scan.
- A repository whose only `codeql-action` step is `upload-sarif` (e.g. a Scorecard workflow) now shows `[ERR]` unless default setup is configured. mcp-workspace itself may be one while its default setup is off (mcp_coder#1163).
```

## Checks

Docs only: there is no code to test, so TDD doesn't apply. Read both files back to check
the Markdown renders cleanly. Then run pytest (`-n auto`) once to confirm nothing else
changed.
