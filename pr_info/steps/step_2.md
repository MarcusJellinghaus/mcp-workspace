# Step 2 — Export IssuePR, IssuePRs and query_issue_prs from github_operations.issues

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md` exactly: test first, then the export, then the release-note line. Step 1 is already committed. Keep the change minimal; don't touch `toolset/github_read.py` (its lazy deep import stays) or the top-level `github_operations/__init__.py`. Run the project's checks and produce one commit.

## Precondition

`docs/release-notes.md` contains the heading `## Next minor release — query_issue_prs: PR times, public API (#494)` added in step 1. If it is missing, write one line to `pr_info/.blocked.txt` and stop.

## WHERE

- `tests/github_operations/issues/test_issues_exports.py`
- `src/mcp_workspace/github_operations/issues/__init__.py`
- `docs/release-notes.md`

## Test first (`test_issues_exports.py`)

Add a second test that follows the existing one:

```python
def test_issue_prs_exported() -> None:
    """IssuePR, IssuePRs and query_issue_prs are importable and in __all__."""
    # pylint: disable-next=import-outside-toplevel
    from mcp_workspace.github_operations.issues import (
        IssuePR,
        IssuePRs,
        query_issue_prs,
    )

    assert callable(query_issue_prs)
    assert IssuePR.__name__ == "IssuePR"
    assert IssuePRs.__name__ == "IssuePRs"
    for name in ("IssuePR", "IssuePRs", "query_issue_prs"):
        assert name in issues.__all__
```

## WHAT / HOW (`issues/__init__.py`)

- Import, placed alphabetically among the existing relative imports (after `.cache_links`, before `.linked_branches_mixin`):

```python
# Issue PRs lookup
from .issue_prs import IssuePR, IssuePRs, query_issue_prs
```

- `__all__`: add a group after `"ClosingPRRef",`:

```python
    # Issue PRs lookup
    "IssuePR",
    "IssuePRs",
    "query_issue_prs",
```

- Module docstring: add the line
  `- Issue PRs lookup: query_issue_prs, IssuePR, IssuePRs`.
- No `IssueManager` method and no top-level `github_operations` export.

## ALGORITHM

None. This is a re-export only.

## DATA

There are no new types. Callers use
`query_issue_prs(issue_manager, n) -> IssuePRs | None`, where `None` means the lookup failed and `IssuePRs()` means there is no data (for example, a PR number).

## Release note (`docs/release-notes.md`)

In the `#494` section, add as the first bullet:

```markdown
- `IssuePR`, `IssuePRs` and `query_issue_prs` are exported from `mcp_workspace.github_operations.issues`. Call `query_issue_prs(issue_manager, n) -> IssuePRs | None` (an issue's closing PRs, open, merged and closed; how it was closed); it returns `None` on any failure and never raises.
```

## Commit

`feat(github_operations): export query_issue_prs from github_operations.issues`
