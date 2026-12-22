# Step 4 — Load an issue once for the view (`get_issue_for_view`)

Read `pr_info/steps/summary.md` first (section "4. `github_issue_view`").

## LLM prompt

> Implement step 4 of `pr_info/steps/summary.md` as described in
> `pr_info/steps/step_4.md`. Tests first, then code. Add the loader and the
> shared comment helper; no tool calls the loader yet. `get_comments`,
> `get_comments_or_raise` and `get_issue_or_raise` keep their behaviour. One commit.

## WHERE

- `src/mcp_workspace/github_operations/issues/comments_mixin.py` — `comment_to_data`
- `src/mcp_workspace/github_operations/issues/issue_reads_mixin.py` — `get_issue_for_view`
- `tests/github_operations/issues/test_issue_view_read.py` (new)

## WHAT

```python
# comments_mixin.py (module level)
def comment_to_data(comment: IssueComment) -> CommentData:
    """Convert a PyGithub IssueComment; used by every comment read."""

# issue_reads_mixin.py
COMMENTS_PER_PAGE = 100

class IssueReadsMixin:
    def _read_issue_with_raw(self, issue_number: int, reject_pull_request: bool = False) -> tuple[IssueData, Issue]:
        """_read_issue's body; also returns the fetched Issue."""
    def _read_issue(...) -> IssueData:            # now: return self._read_issue_with_raw(...)[0]
    @log_function_call
    def get_issue_for_view(self, issue_number: int, include_comments: bool) -> tuple[IssueData, list[CommentData]]:
        """Read an issue and, only when it has any, its comments."""
```

## HOW

- `get_comments_or_raise` builds its list with `comment_to_data` (same output).
- `get_issue_for_view` accepts pull request numbers, like `get_issue_or_raise`,
  and keeps the identity check (`_get_issue_checked` inside `_read_issue_with_raw`)
  and the base-branch fields.
- "Has comments" comes from the raw payload (`github_issue._rawData["comments"]`),
  not from a new `IssueData` field (would change the cached shape). A missing or
  non-int count fetches the comments (safe fallback).
- Comments: `PaginatedList(IssueComment, requester, f"{github_issue.url}/comments",
  {"per_page": COMMENTS_PER_PAGE})`, like `_issue_refs` does for issue lists.

## ALGORITHM

```
data, github_issue = self._read_issue_with_raw(issue_number)
count = github_issue._rawData.get("comments")
if not include_comments or (isinstance(count, int) and count == 0): return data, []
items = PaginatedList(IssueComment, requester, f"{github_issue.url}/comments", {"per_page": 100})
return data, [comment_to_data(c) for c in items]
```

## DATA

`(IssueData, list[CommentData])`; comments in API order. Raises the same
exceptions as `get_issue_or_raise` (and PyGithub's for the comment read).

## TESTS (write first)

`tests/github_operations/issues/test_issue_view_read.py`, with
`tests/_fake_github_api.py` and `IssueManager(repo_url="https://github.com/owner/repo", github_token="t")`:
- issue with `"comments": 0` → `[]`, requests: repo + issue only.
- `"comments": 2` → two `CommentData`; one comments request with `per_page=100`
  in its query string; the issue is requested once.
- `include_comments=False` with comments → no comments request.
- payload without `comments` key → comments requested.
- transferred issue (`repository_url` of another repo) → `IssueIdentityMismatchError`.
- pull request number → returned (not rejected).
- `comment_to_data` output equals what `get_comments_or_raise` returned before
  (existing `tests/github_operations/issues/test_comments_mixin.py` keeps passing).

Slow / integration tests exercising this step: none.
