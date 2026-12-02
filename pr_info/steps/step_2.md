# Step 2 — Formatter: render the PR and Closed lines

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_2.md`)
for issue #440. Step 1 (`issues/issue_prs.py` with `IssuePR` / `IssuePRs`) is
done. TDD: write `tests/github_operations/test_formatters_issue_prs.py` first,
then change `format_issue_view`. Use the MCP tools from `.claude/CLAUDE.md`.
Run pylint, pytest (`-n auto`) and mypy; all must pass. Run `run_format_code`,
then commit only the files of this step with one commit.

## WHERE

- `src/mcp_workspace/github_operations/formatters.py`
- New: `tests/github_operations/test_formatters_issue_prs.py` (not
  `test_formatters.py`: it is at 690 of the 750-line limit)

## WHAT

```python
from mcp_workspace.github_operations.issues.issue_prs import IssuePRs

def format_issue_view(
    issue, comments, max_lines=200, *, trusted, fence_id,
    linked_branches=None, include_linked_branches=False, body_note=None,
    issue_prs: IssuePRs | None = IssuePRs(),
) -> str: ...

def _issue_pr_lines(issue_prs: IssuePRs | None, trusted: frozenset[str]) -> list[str]: ...
```

`IssuePRs()` as default is safe: it is an immutable NamedTuple. If pylint
flags it, use a module constant `_NO_ISSUE_PRS = IssuePRs()` as the default.

## HOW

- In `format_issue_view`, after the `Linked branches:` block:
  `for line in _issue_pr_lines(issue_prs, trusted): header += f"\n{line}"`.
- Update the comment above the summary line so it still describes the line order
  (summary, Linked branches, then PR / Closed lines).
- Docstring: document `issue_prs` — `IssuePRs()` (default) renders nothing,
  `None` renders `PR: unknown (lookup failed)`.
- Prefix via the existing `untrusted_prefix(pr.author, pr.association, trusted)`.

## ALGORITHM

```
if issue_prs is None: return ["PR: unknown (lookup failed)"]
lines = [f"PR: {untrusted_prefix(...)}{pr.ref} {'open (draft)' if pr.state == 'open' and pr.is_draft else pr.state} → {pr.base}" for pr in issue_prs.prs]
if issue_prs.closed:
    COMPLETED → "Closed: completed by {closer}" if closer else "Closed: completed"
    NOT_PLANNED → "Closed: not planned"; DUPLICATE → "Closed: duplicate"; anything else / None → "Closed"
return lines
```

## DATA

List of header lines, in the order given by `issue_prs.prs` (the parser sorts).

## Tests (`test_formatters_issue_prs.py`)

Copy the small `_make_issue` helper pattern from `test_formatters.py` (or
import it if importing a private test helper is already done elsewhere —
otherwise copy). Use `NO_LOGINS = frozenset()`, `FID = "0" * 16`.

- Parametrized line forms (one PR each, OWNER association):
  `#12 open → main`, `#13 open (draft) → main`, `#14 merged → main`,
  `#15 closed → main`, `o/r#3 merged → dev` → `PR: …` line present.
- Closed forms (parametrized `state_reason`, `closer`):
  `COMPLETED`+`"PR #14"` → `Closed: completed by PR #14`;
  `COMPLETED`+`"commit abc1234"`; `COMPLETED`+`"PR o/r#3"`;
  `COMPLETED`+`"commit o/r@abc1234"`; `COMPLETED`+None → `Closed: completed`;
  `NOT_PLANNED` → `Closed: not planned`; `DUPLICATE` → `Closed: duplicate`;
  None → line equals `Closed`.
- `closed=False` with a `state_reason` → no `Closed` line.
- Order: PR lines keep the given order, `Closed` comes after the last PR line,
  and all come after `Linked branches:` (with `include_linked_branches=True`)
  and after the untrusted summary line.
- Untrusted prefix: this repo, association `NONE`, login not allowlisted →
  `PR: [untrusted @mallory] #16 open → main`; same login allowlisted
  (`trusted=frozenset({"mallory"})`) → no prefix; other repo with association
  None → prefixed; null author (`""`) → `[untrusted @ghost]`.
- `issue_prs=None` → `PR: unknown (lookup failed)` and no `Closed` line, even
  for a closed issue.
- Default (`issue_prs` omitted) → no `PR:` and no `Closed` line; existing header
  lines unchanged (`State:` line at index 2, `Linked branches:` at index 3 when
  requested, as `test_format_issue_view_linked_branches` pins).

Existing tests in `test_formatters.py` must pass unchanged.
