# Step 3 — Release notes

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_3.md`)
only; steps 1 and 2 are done. Documentation only, one commit.

## WHERE

- `docs/release-notes.md`

## WHAT

A new section at the top, in the style of the existing ones (short bullets, outcome
first):

```
## Next minor release — issue cache: re-read blocked issues only on change (#522)
```

Bullets:

- An incremental refresh runs the `is:blocked` search first and re-reads a cached
  issue only when the search and the cache disagree (blocked ↔ not blocked), or when a
  blocked issue's `cached_at` is older than 15 min (`BLOCKED_REREAD_MAX_AGE_MINUTES`).
  Unchanged blocked issues cost no single-issue read and no parent sub-issue re-list.
- A failed, truncated (>100) or incomplete search applies only the age limit to cached
  blocked issues it doesn't list.
- `blocked_by_open` and the blocker list of an issue that stays blocked (a blocker
  added or closed among several) can be up to 15 min stale; an unblocked issue is noticed
  at the latest after 15 min plus one poll interval.
- Library API: `search_blocked_numbers` returns `BlockedSearch(numbers, complete)`;
  `reread_blocked_issues` takes `repo_identifier` and replaces
  `reread_newly_blocked_issues`.
- No cache version bump.

## HOW / ALGORITHM / DATA

Not applicable (documentation).

## TESTS

None. Slow / integration tests: none.
