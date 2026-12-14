# Step 1 — PR times on IssuePR and in the query

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` exactly: tests first, then the implementation, then the release note. Keep the change minimal; don't touch `formatters.py`, `toolset/github_read.py` or `issues/__init__.py`. Run the project's checks and produce one commit.

## WHERE

- `tests/github_operations/issues/test_issue_prs.py`
- `src/mcp_workspace/github_operations/issues/issue_prs.py`
- `docs/release-notes.md`
- `vulture_whitelist.py` (only if vulture flags the new fields)

## Tests first (`test_issue_prs.py`)

1. Add `import pytest`.
2. Leave `_pr_node` unchanged. Its default node has no time keys, so every existing equality assertion (6-argument `IssuePR(...)`) stays unchanged and still passes.
3. In `TestParsePRs`, add one parametrized test:

```python
_CREATED = "2026-12-01T10:20:30Z"
_MERGED = "2026-12-02T11:00:00Z"
_CLOSED = "2026-12-03T12:00:00Z"

@pytest.mark.parametrize(
    ("times", "expected"),
    [
        ({"createdAt": _CREATED, "mergedAt": None, "closedAt": None}, (_CREATED, None, None)),
        ({"createdAt": _CREATED, "mergedAt": _MERGED, "closedAt": _MERGED}, (_CREATED, _MERGED, _MERGED)),
        ({"createdAt": _CREATED, "mergedAt": None, "closedAt": _CLOSED}, (_CREATED, None, _CLOSED)),
        ({}, (None, None, None)),
    ],
    ids=["open", "merged", "closed", "keys-missing"],
)
def test_times(self, times: dict[str, Any], expected: tuple[str | None, ...]) -> None:
    node = _pr_node(12)
    node |= times
    pr = _parse(_issue([node]), THIS_REPO).prs[0]
    assert (pr.created_at, pr.merged_at, pr.closed_at) == expected
```

(Wrap lines as the formatter requires; the module-level constants may go next to `THIS_REPO`.)

4. In `TestQueryIssuePRs.test_success`, after the `includeClosedPrs` assertion, add:

```python
for field in ("createdAt", "mergedAt", "closedAt"):
    assert field in payload["query"]
```

## WHAT (`issue_prs.py`)

```python
class IssuePR(NamedTuple):
    """One pull request linked to an issue as closing it.

    created_at / merged_at / closed_at are GraphQL's raw ISO 8601 strings
    with "Z" (e.g. "2026-12-01T10:20:30Z"); merged_at / closed_at are None
    unless the PR is merged / closed, and any of them is None when the
    response lacks the key.
    """

    ref: str
    state: str
    is_draft: bool
    base: str
    author: str
    association: str | None
    created_at: str | None = None
    merged_at: str | None = None
    closed_at: str | None = None
```

The existing six fields keep their trailing comments.

## HOW

- `_ISSUE_PRS_QUERY`: in the `closedByPullRequestsReferences { nodes { ... } }` block, add three lines `createdAt`, `mergedAt` and `closedAt` after `authorAssociation`.
- `_parse`: add three keyword arguments to the `IssuePR(...)` call:
  `created_at=node.get("createdAt"), merged_at=node.get("mergedAt"), closed_at=node.get("closedAt")`.
- No other function changes. `query_issue_prs` keeps its never-raise / `None`-on-failure behaviour.

## ALGORITHM

```
for each closing-PR node (unchanged filtering and sorting):
    build IssuePR as before
    + created_at = node.get("createdAt")
    + merged_at  = node.get("mergedAt")
    + closed_at  = node.get("closedAt")
```

## DATA

`IssuePR(ref, state, is_draft, base, author, association, created_at, merged_at, closed_at)`, where the last three are `str | None`, for example:
- open PR: `(…, "2026-12-01T10:20:30Z", None, None)`
- merged PR: all three set
- closed (unmerged) PR: `created_at` and `closed_at` set

## Release note (`docs/release-notes.md`)

Insert directly below `# Release notes`, above the first existing `## Next minor release` section:

```markdown
## Next minor release — query_issue_prs: PR times, public API (#494)

- `IssuePR` gains `created_at`, `merged_at` and `closed_at` (`str | None`, default `None`), fetched in the same GraphQL request: raw ISO 8601 strings with `Z` (e.g. `2026-12-01T10:20:30Z`). `merged_at` / `closed_at` are `None` unless the PR is merged / closed. Existing positional constructions keep working.
- `github_issue_view` output is unchanged.
```

## Vulture

The issue requires this check: run vulture. If it flags `created_at`, `merged_at` or `closed_at`, add a block below the `OpenPullRequest` entries in `vulture_whitelist.py`:

```python
# IssuePR NamedTuple fields - read by library callers (mcp-coder)
_.created_at
_.merged_at
_.closed_at
```

Add only the names vulture flags. If it flags nothing, leave the file unchanged.

## Commit

`feat(github_operations): add PR created/merged/closed times to IssuePR`
