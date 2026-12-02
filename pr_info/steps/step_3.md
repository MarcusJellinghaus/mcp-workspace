# Step 3 — Wire the lookup into `github_issue_view`

## LLM prompt

Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_3.md`)
for issue #440. Steps 1–2 (`issues/issue_prs.py`, `format_issue_view(issue_prs=…)`)
are done. TDD: add the test stubs and new tool tests first, then change
`github_issue_view`. Use the MCP tools from `.claude/CLAUDE.md`. Run pylint,
pytest (`-n auto`) and mypy; all must pass. Run `run_format_code`, then commit
only the files of this step with one commit.

## WHERE

- `src/mcp_workspace/toolset/github_read.py` (`github_issue_view`)
- `tests/github_operations/test_github_read_tools_issues.py`
- `tests/toolset/test_github_issue_view_body_file.py`

## WHAT

No new function. Inside `github_issue_view`:

```python
from mcp_workspace.github_operations.issues.issue_prs import query_issue_prs  # lazy, next to format_issue_view

try:
    issue_prs = query_issue_prs(manager, number)
except Exception:  # pylint: disable=broad-exception-caught
    logger.debug("Issue PR lookup failed", exc_info=True)
    issue_prs = None
```

## HOW

- Place the lookup after the not-found check (`if not issue["number"]`) and
  before `save_body`; call it on the existing `manager` — no new
  `IssueBranchManager`.
- `allowlist_for` gets the PR associations too:
  ```python
  pr_associations = [pr.association for pr in issue_prs.prs] if issue_prs else []
  trusted = allowlist_for([issue.get("author_association")]
                          + [c["author_association"] for c in comments]
                          + pr_associations)
  ```
  Another repo's PR has `association=None`, so it forces the allowlist read and
  an `OWNER` there never counts.
- Pass `issue_prs=issue_prs` to `format_issue_view`.
- Tool docstring: add one paragraph — the view lists the issue's PRs
  (`PR: #N <state> → <base>`, other repos as `owner/repo#N`, untrusted authors
  prefixed `[untrusted @login]`) and, for a closed issue, a `Closed:` line;
  `PR: unknown (lookup failed)` when the lookup fails; no line does not prove
  that no PR exists (only `Closes #N` / manually linked PRs are found).

## ALGORITHM

```
issue = manager.get_issue(number); not found → error (no lookup)
comments, linked = ... (unchanged)
issue_prs = query_issue_prs(manager, number) or None on any exception
trusted = allowlist_for(issue + comment + PR associations)
body_note = save_body(...) if target
return format_issue_view(..., issue_prs=issue_prs)
```

## DATA

`issue_prs: IssuePRs | None` passed straight to the formatter.

## Tests

Patch target for the lookup (lazy import resolves at call time):
`"mcp_workspace.github_operations.issues.issue_prs.query_issue_prs"`.

Both test files: add an autouse fixture that patches it with
`return_value=IssuePRs()` and yields the mock, e.g.

```python
@pytest.fixture(autouse=True)
def issue_prs_lookup() -> Generator[MagicMock, None, None]:
    """Stub the issue-PR lookup; tests set its return value when needed."""
    with patch(ISSUE_PRS_LOOKUP, return_value=IssuePRs()) as lookup:
        yield lookup
```

This keeps `test_without_body_file_unchanged` and
`test_github_issue_view_linked_branches_off` valid without edits.

New tests in `test_github_read_tools_issues.py`:
- Lines rendered: lookup returns
  `IssuePRs((IssuePR("#7", "merged", False, "main", "bob", "OWNER"),), True, "COMPLETED", "PR #7")`
  → result contains `PR: #7 merged → main` and `Closed: completed by PR #7`;
  lookup called once with `(mock_mgr, 42)`; `mock_branch_cls` (patched
  `IssueBranchManager`) not called.
- Lookup failure: `side_effect=RuntimeError("GraphQL down")` and, separately,
  `return_value=None` → result starts with `# #42`, contains
  `PR: unknown (lookup failed)`, no `Error:`.
- Not found: issue number 0 → lookup not called.
- Allowlist: issue and comments OWNER, lookup returns another repo's PR by
  `carol` (association None) and this repo's PR by `dave` (association `NONE`);
  `mcp_workspace.config.get_trusted_commenters` patched to `{"carol"}` →
  allowlist read once; `PR: o/r#3 …` without prefix; `PR: [untrusted @dave] …`.
- All trusted: lookup returns an OWNER PR → allowlist not read.

Then run the whole suite: `tests/github_operations/test_github_read_tools_reference.py`
also calls `github_issue_view` unstubbed (it gets the failure line). If any of its
tests now fails, add the same autouse fixture there.
