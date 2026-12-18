# Step 2 — "Comment" reviews: `PRFeedback.commented_reviews`, cache miss, `[review comment]`

## LLM prompt

> Read `pr_info/steps/summary.md` (section "Commented reviews") and this file.
> Implement Step 2 with TDD: write the new tests first, then the code. Update the
> listed existing fixtures so the suite stays green. Run the project's required
> checks; commit once.

## WHERE

- `src/mcp_workspace/github_operations/pr_types.py`
- `src/mcp_workspace/github_operations/_pr_feedback_sources.py`
- `src/mcp_workspace/github_operations/pr_feedback_mixin.py`
- `src/mcp_workspace/github_operations/caching/pull_requests.py` — `_feedback`
- `src/mcp_workspace/checks/pr_feedback.py` — `format_pr_feedback`
- Existing tests to adjust:
  - `tests/github_operations/test_pr_feedback_approvals.py` (lines unpacking the 5-tuple → 6-tuple; class docstring "5-tuple" → "6-tuple")
  - `tests/github_operations/caching/_pr_cache_test_helpers.py` (`_feedback()` adds `"commented_reviews": []`)
  - `tests/checks/test_branch_status_pr_feedback.py` (`_empty_feedback()` adds `"commented_reviews": []`)
- New tests:
  - `tests/github_operations/test_pr_feedback_commented_reviews.py`
  - `tests/checks/test_pr_feedback_commented_reviews.py`
  - `tests/github_operations/caching/test_pull_requests_results.py` (one added cache-miss test)

## WHAT

### `pr_types.py`

```python
# A COMMENTED review with a non-empty body; same fields as a change request.
CommentedReviewData = ChangesRequestedData

class PRFeedback(TypedDict):
    ...
    changes_requested: list[ChangesRequestedData]
    commented_reviews: list[CommentedReviewData]   # new, required
    ...
```

Extend the `PRFeedback` docstring by one sentence: `commented_reviews` holds every
`COMMENTED` review with a non-empty body from the newest 100 reviews (first page only),
not only the latest per reviewer.

### `_pr_feedback_sources.py`

```python
def _review_entry(node: dict[str, Any]) -> ChangesRequestedData: ...
def _parse_changes_requested(pr_data: dict[str, Any]) -> list[ChangesRequestedData]: ...  # uses _review_entry
def _parse_commented_reviews(pr_data: dict[str, Any]) -> list[CommentedReviewData]: ...
def fetch_review_data(manager, pr_number) -> tuple[
    list[ReviewThreadData], int, list[ChangesRequestedData],
    list[CommentedReviewData], list[ApprovalData] | None, GithubException | None]: ...
```

Query addition (inside `pullRequest`, next to `latestOpinionatedReviews`):

```graphql
reviews(states: [COMMENTED], last: 100) @include(if: $includeReviews) {
  nodes { author { __typename login } authorAssociation body submittedAt }
}
```

Update the `fetch_review_data` docstring (tuple shape, commented reviews from the
first page only). Early return for `pr_data is None` becomes `([], 0, [], [], None, error)`.

### `pr_feedback_mixin.py`

- `_empty_pr_feedback()` adds `"commented_reviews": []`.
- `_collect_pr_feedback`: unpack the 6-tuple; the `except` path sets
  `commented_reviews = []`; the result dict adds `"commented_reviews": commented_reviews`.
- `get_pr_feedback` docstring mentions commented reviews.

### `caching/pull_requests.py` — `_feedback`

```python
hit, value = self._cached(pr, "feedback", fp)
# Entries written before commented_reviews existed are fetched again.
if hit and "commented_reviews" in value:
    return value
```

### `checks/pr_feedback.py` — `format_pr_feedback`

- Read `all_commented = feedback["commented_reviews"]`.
- Clean shortcut: `if not blocking and not all_comments and not all_commented and not unavailable`.
- `ok()` type union gains nothing new (alias); filter `commented = [r for r in all_commented if ok(r)]`.
- Withheld pairs: add `("review comment", len(all_commented) - len(commented))` after `("review", ...)`.
- Render just before the conversation-comment loop:
  `f"[review comment] {author}{suffix}:\n  {body}"` with `suffix = f" ({submitted_at})"`
  when set, body through `_truncate_body` (sets `body_cut`).
- `collect_pr_feedback` / `blocks_merge` unchanged (not blocking).

## ALGORITHM

```
_review_entry(node): {author: _author_login(node), body: node.body or "",
                      submitted_at: _parse_submitted_at(node.submittedAt),
                      author_association: normalize_author_association(node.authorAssociation)}
_parse_commented_reviews(pr_data):
    nodes = (pr_data.get("reviews") or {}).get("nodes") or []
    return [_review_entry(n) for n in nodes if n is not None and (n.get("body") or "").strip()]
```

## DATA

`PRFeedback["commented_reviews"]`: list of
`{"author": str, "body": str, "submitted_at": str | None, "author_association": str | None}`,
API order; `[]` on empty feedback, invalid PR number, review-read failure, or null
`pullRequest`.

## Tests (write first)

`tests/github_operations/test_pr_feedback_commented_reviews.py` — build a manager and
GraphQL bodies inline (same technique as `_manager` / `_body` in
`test_pr_feedback_approvals.py`, with a `"reviews": {"nodes": [...]}` key):

- `_parse_commented_reviews` keeps a trusted collaborator's review with body; drops
  `None` nodes, `body=""`, `body="  \n"`, `body=None`; keeps two reviews by the same
  author; bot author → `"<slug>[bot]"` (`__typename: "Bot"`); missing / null `reviews` → `[]`.
- `get_pr_feedback(7)` returns the review in `commented_reviews`.
- `fetch_review_data` raising → `commented_reviews == []` and `"threads"` in `unavailable`.
- `get_pr_feedback(0)` → `commented_reviews == []`.

`tests/github_operations/caching/test_pull_requests_results.py` (existing file with the
`feedback`-slot cache tests) — add one test: with the `_Env` helper from
`caching/_pr_cache_test_helpers.py`, write a `feedback` entry without
`commented_reviews` (run once, strip the key from the JSON file), run again →
`_collect_pr_feedback` called a second time and the new value has the key.

`tests/checks/test_pr_feedback_commented_reviews.py` — `format_pr_feedback`:

- a trusted commented review renders `[review comment] alice (2026-01-02T03:04:05+00:00):`
  and its body; output is not `Reviews: clean`.
- an untrusted one is withheld: `Withheld from untrusted authors: 1 review comment`.
- a long body is truncated and adds the full-text hint.
- `collect_pr_feedback` with only a commented review → `blocks_merge is False`.
