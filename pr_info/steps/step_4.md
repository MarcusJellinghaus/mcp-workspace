# Step 4 — `get_issue_events(..., event_types=...)` with `per_page` 100

## LLM prompt
> Read `pr_info/steps/summary.md`, then implement **step 4** as described in `pr_info/steps/step_4.md`.
> TDD: tests first, then the code. Use only the MCP tools listed in `.claude/CLAUDE.md`. Run pylint,
> pytest (`extra_args: ["-n", "auto"]`) and mypy; all must pass. Run `run_format_code`, then make
> exactly one commit with `git_commit` (explicit `paths`).

## Precondition
`github.Consts.mediaTypeLockReasonPreview` exists (check with `get_library_source("github.Issue.Issue.get_events")`,
which uses it). If not, write one line to `pr_info/.blocked.txt` and stop.

## WHERE
- Modify: `src/mcp_workspace/github_operations/issues/events_mixin.py`
- Modify: `tests/github_operations/issues/test_events_mixin.py`
- Modify: `tests/github_operations/caching/_pr_cache_test_helpers.py`
- Modify: `tests/github_operations/caching/test_pull_requests_results.py`
- New: `tests/github_operations/issues/test_events_integration.py`
- Unchanged: `src/mcp_workspace/github_operations/caching/pull_requests.py` (`_label_events` keeps its positional `IssueEventType.LABELED` call)

## WHAT
```python
def _list_issue_events(manager: BaseGitHubManager, issue: Issue) -> PaginatedList[IssueEvent]: ...

class EventsMixin:
    def get_issue_events(
        self: BaseGitHubManager,
        issue_number: int,
        event_type: IssueEventType | None = None,
        event_types: Collection[IssueEventType] | None = None,
    ) -> list[EventData]: ...
```

## HOW
- Imports: `from collections.abc import Collection`, `from github import Consts`, `from github.Issue import Issue`, `from github.IssueEvent import IssueEvent`, `from github.PaginatedList import PaginatedList`.
- `_list_issue_events` is module-level (so the unbound call from `PullRequestCache._label_events` works) and mirrors `issue_reads_mixin._issue_refs`:
  `PaginatedList(IssueEvent, manager._github_client.requester, f"{issue.url}/events", {"per_page": 100}, headers={"Accept": Consts.mediaTypeLockReasonPreview})`.
  Docstring: same endpoint and preview header as `Issue.get_events`, but 100 per page instead of PyGithub's default 30.
- Both paths (`event_type` and `event_types`) use `_list_issue_events`; `issue.get_events()` is no longer called.
- Docstring of `get_issue_events`: document `event_types`, oldest-first order (API order), and the new `Raises` entries (`ValueError` for both/empty; `RuntimeError` on the `event_types` path when the repository is unavailable; the single-type path returns `[]` there).

## ALGORITHM
```
validate_issue_number(issue_number)
if event_type is not None and event_types is not None: raise ValueError("Pass event_type or event_types, not both")
if event_types is not None and not event_types: raise ValueError("event_types must not be empty")
wanted = {event_type.value} if event_type else {t.value for t in event_types} if event_types is not None else None
repo = self._get_repository()
if repo is None: log error; raise RuntimeError(self._last_repository_error or "Repository not accessible") if event_types is not None else return []
issue = self._get_issue_checked(repo, issue_number)          # keeps the transfer guard and its error log
for event in _list_issue_events(self, issue): skip if wanted and event.event not in wanted; else append EventData (conversion unchanged)
```

## DATA
`list[EventData]` (`event`, `label`, `created_at` ISO string, `actor`), in API order = oldest first.

## Tests
`test_events_mixin.py`:
- Add a fixture `list_events(monkeypatch)` that patches `events_mixin._list_issue_events` with a `Mock`; retarget every `mock_issue.get_events.return_value = [...]` to `list_events.return_value = [...]`; in the transferred-issue test assert `list_events.assert_not_called()`.
- `event_types=[LABELED, UNLABELED, CLOSED, REOPENED]` on a mixed list (incl. `assigned`, `commented`) returns only the four types, in input order, with `label` (for label events), `created_at` and `actor`.
- `event_type` + `event_types` → `ValueError`; `event_types=[]` → `ValueError` (no repository call).
- Repository unavailable (`_get_repository` returns `None`, `_last_repository_error = "boom"`): `event_types` path → `RuntimeError` matching "boom"; single-type path → `[]`.
- `_list_issue_events` builds the request correctly: patch `events_mixin.PaginatedList`, call the helper with a manager and an issue whose `url` is `"https://api.github.com/repos/o/r/issues/7"`, assert args `(IssueEvent, <requester>, ".../issues/7/events", {"per_page": 100})` and `headers={"Accept": Consts.mediaTypeLockReasonPreview}`.

PR cache tests:
- `_pr_cache_test_helpers.py`: remove `self.issue.get_events.return_value = [_event()]` from `_Env` (keep `self.issue` for `_get_issue_checked`).
- `test_pull_requests_results.py`: add a module-level autouse fixture `list_events(monkeypatch) -> Mock` that patches `events_mixin._list_issue_events` with `Mock(return_value=[_event()])` (import `_event` from the helpers). Replace `env.issue.get_events.call_count` / `.assert_not_called()` with the same on `list_events` (request the fixture in those tests), and in `TestSteadyState` replace `env.issue.reset_mock()` with `list_events.reset_mock()`. Assertions otherwise unchanged — this shows `_label_events` behaves as before.

Integration (`test_events_integration.py`, `pytestmark = pytest.mark.github_integration`, `issue_manager` fixture built like `issues/test_manager_integration.py` via `tests.conftest.create_github_manager`):
- Label: in test setup, make sure the label `"test"` exists in the integration repo (create it if missing), so the test does not depend on the repo's label set.
- Create an issue with label `"test"`, remove the label, close, reopen.
- The events endpoint can lag behind these writes, so poll `get_issue_events(n, event_types=[LABELED, UNLABELED, CLOSED, REOPENED])` with a bounded loop (e.g. up to 10 tries, `time.sleep(1)` between them, about 10 s in total) until all four event names are present; fail with the last result if the timeout runs out.
- Only then assert: event names `["labeled", "unlabeled", "closed", "reopened"]` and `created_at` non-decreasing (oldest first). Close the issue in `finally`.

## Checks
pylint, pytest (`-n auto`), mypy.
