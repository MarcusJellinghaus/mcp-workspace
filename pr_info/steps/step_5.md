# Step 5 — `PRFeedback.approvals`

## LLM prompt
> Read `pr_info/steps/summary.md`, then implement **step 5** as described in `pr_info/steps/step_5.md`.
> TDD: tests first, then the code. Use only the MCP tools listed in `.claude/CLAUDE.md`. Run pylint,
> pytest (`extra_args: ["-n", "auto"]`) and mypy; all must pass. Run `run_format_code`, then make
> exactly one commit with `git_commit` (explicit `paths`).

## WHERE
- Modify: `src/mcp_workspace/github_operations/pr_types.py`
- Modify: `src/mcp_workspace/github_operations/_pr_feedback_sources.py`
- Modify: `src/mcp_workspace/github_operations/pr_feedback_mixin.py`
- New: `tests/github_operations/test_pr_feedback_approvals.py` (`test_pr_feedback_mixin.py` is on the large-files allowlist; do not grow it)
- Modify: `tests/github_operations/caching/test_pull_requests_results.py` (one PR-cache test for an entry without `approvals`)
- Unchanged: `caching/pull_requests.py` (no `PRS_CACHE_VERSION` bump), `_empty_pr_feedback` (stays without the key)

## WHAT
```python
# pr_types.py
class ApprovalData(TypedDict):
    author: str
    submitted_at: str | None
    author_association: str | None

class PRFeedback(TypedDict):
    ...existing fields...
    approvals: NotRequired[list[ApprovalData]]

# _pr_feedback_sources.py
def _parse_approvals(pr_data: dict[str, Any]) -> list[ApprovalData] | None: ...
def fetch_review_data(manager, pr_number) -> tuple[
    list[ReviewThreadData], int, list[ChangesRequestedData],
    list[ApprovalData] | None, GithubException | None]: ...
```

## HOW
- `pr_types.py`: import `NotRequired` from `typing`. `PRFeedback` docstring: `approvals` is absent when the review data could not be read, and in cache entries written before the field existed; read it with `.get("approvals")` — `None` means unknown, not "not approved". Only latest opinionated reviews (one per reviewer), page 1.
- `_pr_feedback_sources.py`: add `ApprovalData` to the `TYPE_CHECKING` import. `_parse_approvals` mirrors `_parse_changes_requested` (same node loop, `_author_login`, `_parse_submitted_at`, `normalize_author_association`), keeping `state == "APPROVED"`, no `body`. Unlike `_parse_changes_requested`, it returns `None` (not `[]`) when `latestOpinionatedReviews` is null or missing — e.g. page 1 came back with both data and an error that nulled that field — so `_collect_pr_feedback` leaves the `approvals` key out and the missing key reads as unknown, not "not approved". In `fetch_review_data`: early return becomes `([], 0, [], None, error)`; after `changes_requested = _parse_changes_requested(pr_data)` add `approvals = _parse_approvals(pr_data)`; final return `(unresolved_threads, resolved_count, changes_requested, approvals, error)`. Update the docstring (5-tuple, `None` = unknown).
- `pr_feedback_mixin._collect_pr_feedback`: see ALGORITHM. No `reviewDecision` anywhere.

## ALGORITHM
```
approvals: list[ApprovalData] | None = None
try:
    threads, resolved_count, changes_requested, approvals, review_error = fetch_review_data(self, pr_number)
    ...unchanged review_error handling...
except Exception as e: ...unchanged fallback (approvals stays None)...
feedback: PRFeedback = {...unchanged keys...}
if approvals is not None: feedback["approvals"] = approvals
return feedback
```

## DATA
- Success: `feedback["approvals"] == [{"author": "alice", "submitted_at": "2026-01-02T03:04:05+00:00", "author_association": "MEMBER"}]`.
- Review data unreadable (exception, `pullRequest` null, or `latestOpinionatedReviews` null/missing): no `"approvals"` key.
- `_empty_pr_feedback()`: no `"approvals"` key.

## Tests (`test_pr_feedback_approvals.py`, unit only — one token cannot approve its own PR)
- `_parse_approvals`: keeps only `APPROVED` nodes (ignores `CHANGES_REQUESTED`, `COMMENTED`, `None` nodes); bot author → `<slug>[bot]`; null author → `""`; association normalized; `submittedAt` → isoformat, bad value → `None`; missing or null `latestOpinionatedReviews` → `None`; present with no `APPROVED` nodes → `[]`.
- `fetch_review_data` with a mocked requester (build a `PullRequestManager(repo_url="https://github.com/test/repo.git", github_token="dummy-token")` and mock `_repository` and `_github_client._Github__requester.requestJsonAndCheck`, as `TestGetPRFeedback` in `test_pr_feedback_mixin.py` does): approvals come from page 1 only when a second page also carries reviews; null `pullRequest` on page 1 → approvals element is `None`.
- `get_pr_feedback` / `_collect_pr_feedback`: success → `approvals` present; `fetch_review_data` raising (patch `_pr_feedback_sources.fetch_review_data` with `side_effect`) → key absent; null `pullRequest` → key absent; page 1 with data plus an error and `latestOpinionatedReviews: null` → key absent; invalid PR number → key absent.

PR cache (`tests/github_operations/caching/test_pull_requests_results.py`, next to the existing `feedback` slot tests):
- A `prs.json` `feedback` slot written without `approvals` (use the `_Env` / `_one_run` helpers from `caching/_pr_cache_test_helpers.py`, whose `_feedback()` has no `approvals`) is returned on a cache hit and `.get("approvals")` is `None`.

## Checks
pylint, pytest (`-n auto`), mypy. Existing `test_pr_feedback_mixin.py` tests do not mock `fetch_review_data`'s tuple, so they need no change; if any fails on the new key or tuple length, adjust only that assertion.
