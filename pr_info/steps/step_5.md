# Step 5: Docs

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_5.md`. Steps 1-4 are
> done. Update the docs to match the code. Finish with one commit's worth of
> changes.

## WHERE / WHAT

- `docs/github-caches.md`
  - Conditional requests: the five requests, 304 reuses the stored data and
    counts as freshly checked, where ETags are kept, expiry.
  - When no ETag is sent or stored: full refresh, `bypass_prs`, full first page
    or more pages, trust lookups in the issue list, no string token.
  - "2 requests per snapshot" for run markers: both are conditional.
  - Accepted case: a replayed issue counts as read for the blocked state; the
    full refresh corrects it at the latest.
- `docs/github-traffic.md`: replace "not measured yet" for 304 answers with the
  probe result of 2027-01-01: 304 answers left `x-ratelimit-used` unchanged, each
  200 cost 1.
- `docs/release-notes.md`: new entry at the top for #543, including the
  `per_page=100` page size and the new cache keys (versions unchanged).

## HOW / ALGORITHM / DATA

Text only; no code change.

## TESTS

None.
