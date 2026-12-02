# Step 3 — README and release notes

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_3.md` exactly. Steps 1 and 2 are already committed.
> This is a docs-only change. Edit only `README.md` and `docs/release-notes.md`. Run pylint, pytest (`-n auto`) and mypy to confirm everything is still green. Then run the formatter and make one commit.

## Precondition

`fetch_review_data` in `src/mcp_workspace/github_operations/_pr_feedback_sources.py` selects `author { __typename login }`. If it does not, write one line to `pr_info/.blocked.txt` and stop.

## WHERE

- `README.md`: section "GitHub configuration" (`trusted_commenters` bullet and the TOML example) and section "Commenter trust" (first paragraph)
- `docs/release-notes.md`: top of the file

## WHAT / HOW

**README "GitHub configuration"**
- `trusted_commenters` bullet: append "List bots as `<slug>[bot]`, e.g. `github-advanced-security[bot]` for code scanning."
- TOML example: `trusted_commenters = ["dependabot[bot]", "github-advanced-security[bot]"]`.

**README "Commenter trust", first paragraph.** Replace the parenthetical "(case-insensitive; include the `[bot]` suffix, e.g. `dependabot[bot]`)" with two parts:
- "(case-insensitive)".
- A new sentence: List GitHub App bots as `<slug>[bot]`, e.g. `dependabot[bot]` or `github-advanced-security[bot]` (code scanning). A bare name such as `github-advanced-security` trusts a user account of that name.

Do not claim that every bot login ends in `[bot]`. Copilot bots are a known exception the issue leaves out of scope.

**`docs/release-notes.md`.** Insert a new entry directly under `# Release notes`, above the #433 entry:

```markdown
## Next minor release — bot review authors reported as `<slug>[bot]` (#439)

- `check_branch_status`, mcp-coder's `check-branch-status` CLI and mcp-coder PR-health report the author of bot review threads and changes-requested reviews as `<slug>[bot]` (e.g. `github-advanced-security[bot]`), as the REST-based tools already did; was the bare slug.
- `trusted_commenters`: list a bot once, as `<slug>[bot]`; that form now matches in every tool. A bare entry such as `github-advanced-security` no longer trusts these bot items (no migration step) and trusts a user account of that name.
- mcp-coder PR-health reads feedback through the PR cache; cached entries keep the bare login until they expire (6 h), longer while a not-yet-upgraded install on the same machine keeps writing the cache file. The cache version is unchanged.
```

## ALGORITHM / DATA

None. This step changes docs only.

## Commit

`docs: list bots as <slug>[bot] in trusted_commenters (#439)`
