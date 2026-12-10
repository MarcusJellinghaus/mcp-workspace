# Step 1 — List fields in `OpenPullRequest`, parsing, snapshot reuse guard

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` exactly: tests first, then the implementation, then the docs. Use the MCP tools only (see `.claude/CLAUDE.md`). Run `run_format_code`, `run_mypy_check`, `run_ruff_check`, and pytest on `tests/github_operations/caching/` with `markers=["not git_integration and not github_integration"]`, then the full unit suite. All must pass. This step is one commit. Do not edit `pr_info/TASK_TRACKER.md`.

The new keys and the reuse guard belong in one commit: without the guard, a recent old-shaped snapshot would be reused and its PRs would lack the new keys.

## WHERE

- `src/mcp_workspace/github_operations/caching/pull_requests.py`
- `tests/github_operations/caching/test_pull_requests_snapshot.py`
- `tests/github_operations/caching/_pr_cache_test_helpers.py`
- `README.md` (section "GitHub caches")
- `docs/release-notes.md`

## Tests first

### Helper updates (required: a plain `Mock()` attribute is not iterable and not JSON-serialisable)

- `test_pull_requests_snapshot.py::_mock_pr`: set `pr.title = f"PR {number}"`, `pr.html_url = f"https://github.com/{owner}/r/pull/{number}"`, `pr.assignees = []`, `pr.requested_reviewers = []`.
- `test_pull_requests_snapshot.py::_open_pr`: add the matching `title`, `html_url`, `assignees=[]` and `requested_reviewers=[]`. This keeps `test_parse_list_item`, `TestSave.test_fresh_snapshot_written` and `TestDuplicateProtection.test_recent_snapshot_reused` valid.
- `_pr_cache_test_helpers.py::_pr_list_item`: set the same four attributes (`title`, `html_url`, `[]`, `[]`). Leave `_open_pr` in that file unchanged.

### New tests in `test_pull_requests_snapshot.py`

In `TestParser`:

1. `test_parse_missing_list_fields` — a `types.SimpleNamespace` list item with every attribute `_parse_pr` used before (number, head, base, updated_at, user, author_association, draft) but none of the four new attributes. Pass it as `_parse_pr(cast(PullRequest, item))` (`cast` from `typing`, `PullRequest` from `github.PullRequest`): mypy runs strict on `tests.*`. Expect `title == ""`, `html_url == ""`, `assignees == []`, `requested_reviewers == []`.
2. `test_parse_real_payload` — parametrised over two payloads, each building a real `github.PullRequest.PullRequest(requester, {}, payload)` with `requester = Mock()`:
   - `full`: `title`, `html_url`, `assignees=[{"login": "bob"}]`, `requested_reviewers=[{"login": "carol"}]` → those values.
   - `null`: `title=None`, `html_url=None`, `assignees=None`, `requested_reviewers=None` → `""`, `""`, `[]`, `[]`. The other fields are still parsed, e.g. `number`, `head_branch`.
   
   Both payloads also carry `number`, `head` / `base` (`ref`, `sha`, `label`), `updated_at` (`"2026-10-27T10:00:00Z"`), `user` (`{"login": "alice"}`), `author_association`, `draft`, `url`. Assert `requester.requestJsonAndCheck.assert_not_called()`.
   
   **Precondition:** if `requestJsonAndCheck` is called for the `full` payload, the issue's no-lazy-load premise is wrong. Write one line to `pr_info/.blocked.txt` and stop.

In `TestDuplicateProtection`:

3. `test_recent_snapshot_without_list_fields_refetched` — write an old-shaped snapshot 10 s old. Its PR "1" is `_open_pr(1, "1-a")` with the four new keys removed. Pass results `{"1": {"ci": _slot()}}`. Load with `_repo([_mock_pr(1, "1-a")])`, call `find_pr("1-a")` and `save()`. Expect: `get_pulls` called once; the returned PR has `"title"`; on disk the snapshot PR "1" has all four keys and `results["1"]["ci"]` is still present.

In `TestSave`:

4. `test_newer_old_shaped_disk_snapshot_wins` — load with `_repo([_mock_pr(1, "1-a")])` and call `find_pr("1-a")`. Then `_write` a snapshot with `fetched_at = utc_now() + 5 s` and an old-shaped PR "1" (keys removed). `cache.save()` must not raise, and `_read()["snapshot"]` equals that written snapshot.

Existing tests must pass unchanged, in particular `TestSteadyState` in `test_pull_requests_alerts.py` and `test_pull_requests_results.py` (`len(env.repo.method_calls) == 2`).

## WHAT / HOW — implementation

In `pull_requests.py`:

```python
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict, TypeVar
from github.GithubException import BadAttributeException

class OpenPullRequest(TypedDict):
    ...  # existing keys unchanged
    title: NotRequired[str]
    html_url: NotRequired[str]
    assignees: NotRequired[list[str]]  # logins
    requested_reviewers: NotRequired[list[str]]  # user logins; pending requests only

# Keys a loaded snapshot's PRs must have to be reused.
_LIST_FIELDS = ("title", "html_url", "assignees", "requested_reviewers")

def _logins(pr: PullRequest, name: str) -> list[str]:
    """Return the logins of a user-list property; [] if missing or null."""
```

### ALGORITHM — `_logins`

```
try:
    users = getattr(pr, name, None) or []
except BadAttributeException:   # null list on a real PullRequest
    return []
return [u.login for u in users]
```

### `_parse_pr` — add to the `OpenPullRequest(...)` call

```
title=getattr(pr, "title", None) or "",
html_url=getattr(pr, "html_url", None) or "",
assignees=_logins(pr, "assignees"),
requested_reviewers=_logins(pr, "requested_reviewers"),
```

Extend the docstring: it reads only list-item properties and never `raw_data`, which would complete the object with one GET per PR.

### `_snapshot_or_fetch` — reuse condition

```
if (
    loaded
    and is_within_duration(parse_iso_timestamp(loaded["fetched_at"]), DUPLICATE_PROTECTION_SECONDS, now)
    and all(k in pr for pr in loaded["prs"].values() for k in _LIST_FIELDS)
):
    reuse
else:
    fetch (unchanged)
```

Add a short comment: the check is on key presence, not truthiness, because empty lists are normal. Do **not** touch `_valid_snapshot`, `save()`, `_merged_snapshot` or `PRS_CACHE_VERSION`.

## DATA

`OpenPullRequest` from `_parse_pr` now always holds the four keys: `title: str`, `html_url: str` (`""` if missing or null), `assignees: list[str]`, `requested_reviewers: list[str]` (`[]` if missing or null). Snapshot dicts on disk gain the same keys. The file version is unchanged.

## Docs

- **Module docstring:** the snapshot PRs carry title, URL, assignee logins and requested-reviewer logins from the list payload; a loaded snapshot whose PRs lack these keys is fetched again even inside the 60 s window.
- **README "GitHub caches":**
  - In the "What is cached" table, snapshot row: "— (re-fetched after 60 s duplicate protection, or when its PRs lack the list fields)".
  - Add one sentence after the table: `OpenPullRequest` carries `title`, `html_url`, `assignees` and `requested_reviewers` (user logins, pending requests only); the keys are optional, so read them with `.get()` defaults.
- **`docs/release-notes.md`:** new top section `## Next minor release — PullRequestCache open-PR list fields (#481)` with bullets:
  - The new `OpenPullRequest` keys are `NotRequired`; read them with `.get()`.
  - A cache file without them is fetched again once; there is no version bump and stored results are kept.
