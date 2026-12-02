# Step 2 — Feedback query selects `__typename`; parsers report `<slug>[bot]`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md` exactly. Step 1 (`bot_login` in `github_operations/trust.py`) is already committed.
> Write the tests first and confirm that the end-to-end test fails on the unchanged code. Then implement. Run pylint, pytest (`-n auto`) and mypy until all pass. Then run the formatter and make one commit.
> Do not touch the README or the release notes; step 3 covers them. Do not change `PRS_CACHE_VERSION`.

## Precondition

`bot_login` exists in `src/mcp_workspace/github_operations/trust.py`. If it does not, write one line to `pr_info/.blocked.txt` and stop.

## Goal

Make review-thread comments and changes-requested reviews from GitHub App bots carry the author `<slug>[bot]`, so a `<slug>[bot]` allowlist entry trusts them in `check_branch_status`.

## WHERE

- `src/mcp_workspace/github_operations/_pr_feedback_sources.py`
- `tests/github_operations/test_pr_feedback_mixin.py`

## WHAT

New private function in `_pr_feedback_sources.py`, placed above `_parse_changes_requested`:

```python
def _author_login(node: dict[str, Any]) -> str:
    """Return a GraphQL node's author login, ``<slug>[bot]`` for bots.

    Returns:
        The login, ``""`` for a null author (ghost user).
    """
```

## HOW

- Extend the import to `from .trust import bot_login, normalize_author_association`.
- In the `fetch_review_data` query, change both `author { login }` selections to `author { __typename login }`: the `comments.nodes` selection and the `latestOpinionatedReviews.nodes` selection.
- `_parse_changes_requested`: `"author": _author_login(node)`.
- `_parse_thread_nodes`: `author = _author_login(first)`.
- Nothing else changes. `is_trusted_author`, `checks/pr_feedback.py`, the `pr_types` TypedDicts and the PR cache stay as they are.

## ALGORITHM

```
author = node.get("author") or {}
return bot_login(author.get("login") or "", author.get("__typename"))
```

## DATA

`ReviewThreadData["author"]` and `ChangesRequestedData["author"]` stay `str`. For a `Bot` author the value is now `<slug>[bot]`; otherwise it is unchanged. A null author is still `""`.

## Tests (write first) — `tests/github_operations/test_pr_feedback_mixin.py`

1. **Parser test** (module level, near the other direct parser tests). One parametrized test calls `_parse_thread_nodes` and `_parse_changes_requested` directly. Both are already imported. Cases are `(author, expected)`:
   - `({"__typename": "Bot", "login": "x"}, "x[bot]")`
   - `({"__typename": "User", "login": "x"}, "x")`
   - `({"login": "x"}, "x")`
   - `(None, "")`

   Minimal `pr_data`:
   ```python
   {
       "reviewThreads": {"nodes": [{"id": "T", "isResolved": False,
           "comments": {"nodes": [{"author": author, "body": "b"}]}}]},
       "latestOpinionatedReviews": {"nodes": [
           {"state": "CHANGES_REQUESTED", "author": author, "body": "b"}]},
   }
   ```
   Assert `_parse_thread_nodes(pr_data)[0][0]["author"] == expected` and `_parse_changes_requested(pr_data)[0]["author"] == expected`.

2. **Query test:** rename `test_graphql_query_requests_author_association` to `test_graphql_query_requests_author_fields`. Update its docstring and add `assert query.count("__typename") == 2` next to the existing `authorAssociation` count.

3. **End-to-end trust test** (in `TestGetPRFeedback`, using `mock_manager` and `self._setup_mocks`). Parametrize `(trusted, shown)` over:
   - `(frozenset({"github-advanced-security[bot]"}), True)`
   - `(frozenset({"github-advanced-security"}), False)`

   The GraphQL response has one unresolved thread whose first comment is `{"author": {"__typename": "Bot", "login": "github-advanced-security"}, "authorAssociation": "NONE", "body": "bot finding", "path": "src/foo.py", "line": 1, "diffHunk": "@@", "databaseId": 1}`, plus `"latestOpinionatedReviews": {"nodes": []}`. Pass `comments=[]` and `alerts_response=[]`.

   Call `text, _, _ = collect_pr_feedback(mock_manager, 42, trusted)`.
   - `shown`: `"bot finding" in text` and `"Withheld from untrusted authors" not in text`.
   - Otherwise: `"Withheld from untrusted authors: 1 thread" in text` and `"bot finding" not in text`.

   Run this test before the implementation change. The `shown=True` case must fail on the current code. If it passes, write one line to `pr_info/.blocked.txt` and stop.

The existing tests must pass unchanged. Their fixtures omit `__typename`, which means not-a-bot.

## Commit

`fix(pr_feedback): report GraphQL bot review authors as <slug>[bot]`
