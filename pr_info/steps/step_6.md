# Step 6 — Integration test against the test repo

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_6.md`: one new
> `github_integration` test module that drives the two tools on real throwaway issues. Run pylint,
> mypy and the unit suite (`-n auto`). Then run this module once:
> `run_pytest_check(markers=["github_integration"], extra_args=["-n", "0", "tests/github_operations/test_github_dependencies_integration.py"])`.
> It skips without a token. Produce one commit.

## WHERE

- New: `tests/github_operations/test_github_dependencies_integration.py`

## WHAT

```python
pytestmark = pytest.mark.github_integration

def _tools(project_dir: Path) -> dict[str, Callable[..., Any]]      # {spec.name: spec.fn for spec in tool_specs(project_dir)}
def _poll(fetch: Callable[[], T], ok: Callable[[T], bool], timeout: float = 60, interval: float = 2) -> T
def _wait_link(manager: IssueManager, repo: str, blocked: int, blocker: int, present: bool) -> None

def test_blocked_by_lifecycle(github_test_setup: GitHubTestSetup) -> None
def test_cache_blocked_query_accepted(github_test_setup: GitHubTestSetup) -> None
```

## HOW

- `project_dir = github_test_setup["project_dir"]`; `manager = IssueManager(project_dir=project_dir)`;
  `repo = manager.repo_identifier.full_name`.
- Create two issues with `manager.create_issue(title="Integration test blocker - safe to close", ...)`
  (A = blocker, B = blocked). Wrap everything after creation in `try/finally` that calls
  `manager.close_issue` on both.
- `_wait_link` polls `manager.list_dependencies(repo, blocked, "blocked_by")` until the link is
  present or absent: the list lags, and the tools' own pre-check reads it.
- `_poll` raises `AssertionError` with the last value on timeout. Use `time.sleep`.
- Same repo only: no cross-repo links (one CI test repo; no events on real repos' timelines).

## ALGORITHM — `test_blocked_by_lifecycle`

```
forms = [A, f"#{A}", f"{repo}#{A}", f"{https_url}/issues/{A}"]       # https_url = manager.repo_identifier.https_url
for form in forms: assert add(B, form) startswith f"Marked #{B} as blocked by #{A} — {B_url}"; _wait_link(present)
                   assert remove(B, form) startswith f"Removed blocker #{A} from #{B} — {B_url}"; _wait_link(absent)
add(B, A); _wait_link(present); assert "already blocked by #A" in add(B, A)
_poll(get_issue(B), blocked_by_open == 1); assert f"#{A}" in the "Blocked by:" line of github_issue_view(B)
remove(B, A); _wait_link(absent); assert "not blocked by #A" in remove(B, A)
add(B, A); close_issue(A); _poll(get_issue(B), blocked_by_open == 0 and blocked_by_total == 1)
```

- After every write, check that the reply's URL is B's `url` (from `create_issue`).

## ALGORITHM — `test_cache_blocked_query_accepted`

```
query = blocked_search_query(manager.repo_identifier)   # from cache_dependencies: the cache step's exact query
results = search_issues_advanced(manager._github_client, query, None, None, per_page=100)
list(islice(results, 100)); assert isinstance(results.totalCount, int)   # no 422 = query accepted
```

No assertion on the result contents: the search index lags.

## Precondition

If the dependency endpoint call fails with 403 or 404 while the issues themselves are readable (the
token can't use the dependency endpoints), write one line to `pr_info/.blocked.txt` naming the status
and endpoint, and stop.

## DATA

None (test only).

## Checks

`run_pylint_check`, `run_mypy_check`, `run_pytest_check(extra_args=["-n", "auto"])` (the
integration test is deselected or skipped there), then the single-module integration run above.
Then `run_format_code` and commit.
