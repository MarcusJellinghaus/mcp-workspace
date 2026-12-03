# Step 12 — README

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_12.md`).
> Implement step 12 only. Steps 1–11 are done. Documentation only.
> Run pylint, pytest (`-n auto`), mypy and `check_file_size(max_lines=750)`; all must pass. Produce exactly one commit.
> README.md is at 731 lines: the additions must keep it within the 750-line limit (prefer editing existing lines over adding new ones).

## WHERE

- `README.md` — the "Issue rows" bullet (~line 138) and the tool table (~lines 359–368).

## WHAT

- Issue rows bullet: `github_issue_list` rows read `#N [state] [blocked by N open] [untrusted @login] Title` — the dependency marker first, then the untrusted prefix directly before the title. `github_subissue_list` rows read `#N  state  [blocked by #3]  [untrusted @login] Title`.
- Tool table:
  - `github_issue_view`: `Blocked by:` / `Blocking:` lines for native dependency links.
  - `github_issue_list`: `blocked` param (native links only, not the `blocked` label).
  - `github_subissue_list`: marks open sub-issues with open blockers.
  - `github_search`: `is:blocked`, `is:blocking`, `blocked-by:`, `blocking:` use GitHub's advanced search.

## HOW

Match the existing table's one-line style; no new sections.

## Tests

None (docs). Run the checks to confirm nothing else changed.
