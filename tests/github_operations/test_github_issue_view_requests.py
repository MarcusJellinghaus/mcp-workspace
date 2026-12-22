"""Request counts and the connection stop of github_issue_view, on a fake GitHub API."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from requests.exceptions import ConnectionError as RequestsConnectionError

from mcp_workspace.github_operations.issues import CacheData, IssueData, IssueManager
from mcp_workspace.github_operations.issues._cache_io import (
    _get_cache_file_path,
    _save_cache_file,
)
from mcp_workspace.github_operations.issues.cache import CACHE_SCHEMA_VERSION
from tests._fake_github_api import FakeGitHubApi
from tests.conftest import ToolMap

API = "https://api.github.com"
REPO_PATH = "/repos/owner/repo"
ISSUE_PATH = f"{REPO_PATH}/issues/5"
COMMENTS_PATH = f"{ISSUE_PATH}/comments"
GRAPHQL_PATH = "/graphql"
USER_PATH = "/user"
_ISSUE_MANAGER = "mcp_workspace.toolset._issue_view.issue_manager"
_UNKNOWN = "unknown (lookup failed)"


def _repo_payload() -> dict[str, Any]:
    return {
        "id": 1,
        "name": "repo",
        "full_name": "owner/repo",
        "owner": {"login": "owner", "type": "User"},
        "url": API + REPO_PATH,
        "html_url": "https://github.com/owner/repo",
        "default_branch": "main",
    }


def _issue_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": 5,
        "number": 5,
        "title": "View issue",
        "body": "Plain body without sections.",
        "state": "open",
        "labels": [],
        "assignees": [],
        "user": {"login": "owner", "type": "User"},
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-02T00:00:00Z",
        "closed_at": None,
        "html_url": "https://github.com/owner/repo/issues/5",
        "url": API + ISSUE_PATH,
        "repository_url": API + REPO_PATH,
        "locked": False,
        "author_association": "OWNER",
        "comments": 0,
    }
    payload.update(overrides)
    return payload


def _summary(blocked_by: int, blocking: int) -> dict[str, int]:
    return {
        "blocked_by": blocked_by,
        "total_blocked_by": blocked_by,
        "total_blocking": blocking,
    }


def _comment_payload(comment_id: int) -> dict[str, Any]:
    return {
        "id": comment_id,
        "body": f"comment {comment_id}",
        "user": {"login": "owner", "type": "User"},
        "created_at": "2026-01-03T00:00:00Z",
        "updated_at": "2026-01-04T00:00:00Z",
        "html_url": f"https://github.com/owner/repo/issues/5#issuecomment-{comment_id}",
        "url": f"{API}{REPO_PATH}/issues/comments/{comment_id}",
        "author_association": "OWNER",
    }


def _ref(number: int, state: str = "OPEN") -> dict[str, Any]:
    return {
        "number": number,
        "state": state,
        "repository": {"nameWithOwner": "owner/repo"},
    }


def _links_issue(**overrides: Any) -> dict[str, Any]:
    issue: dict[str, Any] = {
        "closed": False,
        "stateReason": None,
        "closedByPullRequestsReferences": {
            "nodes": [
                {
                    "number": 12,
                    "state": "OPEN",
                    "isDraft": False,
                    "baseRefName": "main",
                    "repository": {"nameWithOwner": "owner/repo"},
                    "author": {"__typename": "User", "login": "owner"},
                    "authorAssociation": "OWNER",
                }
            ]
        },
        "timelineItems": {"nodes": []},
        "linkedBranches": {"nodes": [{"ref": {"name": "5-view-branch"}}]},
        "blockedBy": {"nodes": []},
        "blocking": {"nodes": []},
    }
    issue.update(overrides)
    return issue


def _links_body(issue: Any = None, errors: list[Any] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "data": {"repository": {"issue": _links_issue() if issue is None else issue}}
    }
    if errors is not None:
        body["errors"] = errors
    return body


def _graphql(
    links: Callable[[], Any] | Any, editor: str | None = None
) -> Callable[[Any], Any]:
    """Answer the editor query with ``editor``, the links query with ``links``.

    A callable ``links`` is called per request, so it may raise.
    """

    def answer(request: Any) -> Any:
        query = request["query"]
        if "editor" in query:
            return {
                "data": {
                    "repository": {
                        "issue": {"editor": {"__typename": "User", "login": editor}}
                    }
                }
            }
        return links() if callable(links) else links

    return answer


def _raise_connection_error() -> Any:
    raise RequestsConnectionError("connection refused")


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeGitHubApi:
    """Fake GitHub API answering the repo, issue #5 and the links query."""
    api = FakeGitHubApi()
    api.route("GET", REPO_PATH, 200, _repo_payload())
    api.route("GET", ISSUE_PATH, 200, _issue_payload())
    api.route("GET", COMMENTS_PATH, 200, [_comment_payload(11), _comment_payload(12)])
    api.route("GET", USER_PATH, 200, {"login": "token-user", "id": 9})
    api.route("POST", GRAPHQL_PATH, 200, _graphql(_links_body()))
    api.install(monkeypatch)
    return api


def _new_manager() -> IssueManager:
    return IssueManager(repo_url="https://github.com/owner/repo", github_token="t")


@pytest.fixture
def view(tools: ToolMap) -> Any:
    """Call github_issue_view with a fresh real IssueManager per call."""
    with patch(_ISSUE_MANAGER, side_effect=lambda *_args: _new_manager()):
        yield tools["github_issue_view"]


def _paths(api: FakeGitHubApi) -> list[str]:
    return [urlsplit(url).path for _verb, url in api.calls]


def _cache_path() -> Path:
    return _get_cache_file_path(_new_manager().repo_identifier)


def _seed_cache(entry: IssueData) -> None:
    data: CacheData = {
        "last_checked": "2026-01-01T00:00:00Z",
        "version": CACHE_SCHEMA_VERSION,
        "issues": {"5": entry},
    }
    assert _save_cache_file(_cache_path(), data) is True


def _cached_entry(**fields: Any) -> IssueData:
    entry: dict[str, Any] = {
        "number": 5,
        "state": "open",
        "labels": ["old-label"],
        "updated_at": "2025-12-01T00:00:00Z",
        "url": "https://github.com/owner/repo/issues/5",
        "title": "Old title",
        "body": "Old body",
        "assignees": [],
        "user": "owner",
        "created_at": "2026-01-01T00:00:00Z",
        "locked": False,
        "author_association": "OWNER",
    }
    entry.update(fields)
    return cast(IssueData, entry)


def _read_cache() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(_cache_path().read_text(encoding="utf-8")))


def test_no_comments_three_requests_then_two(fake: FakeGitHubApi, view: Any) -> None:
    result = view(number=5)

    assert "View issue" in result
    assert "PR: #12 open → main" in result
    assert _paths(fake) == [REPO_PATH, ISSUE_PATH, GRAPHQL_PATH]

    fake.calls.clear()
    view(number=5)

    assert _paths(fake) == [ISSUE_PATH, GRAPHQL_PATH]


def test_comments_add_one_request(fake: FakeGitHubApi, view: Any) -> None:
    fake.route("GET", ISSUE_PATH, 200, _issue_payload(comments=2))

    result = view(number=5)

    assert "comment 11" in result
    assert "comment 12" in result
    assert _paths(fake) == [REPO_PATH, ISSUE_PATH, COMMENTS_PATH, GRAPHQL_PATH]
    comment_url = fake.calls[2][1]
    assert parse_qs(urlsplit(comment_url).query)["per_page"] == ["100"]


def test_untrusted_base_branch_adds_editor_and_user_lookup(
    fake: FakeGitHubApi, view: Any
) -> None:
    fake.route(
        "GET",
        ISSUE_PATH,
        200,
        _issue_payload(
            body="### Base Branch\n\nfeature/x\n",
            user={"login": "stranger", "type": "User"},
            author_association="NONE",
        ),
    )
    fake.route("POST", GRAPHQL_PATH, 200, _graphql(_links_body(), editor="editor"))

    view(number=5)

    assert _paths(fake) == [
        REPO_PATH,
        ISSUE_PATH,
        GRAPHQL_PATH,
        USER_PATH,
        GRAPHQL_PATH,
    ]


def test_linked_branches_cost_no_extra_request(fake: FakeGitHubApi, view: Any) -> None:
    result = view(number=5, include_linked_branches=True)

    assert "Linked branches: 5-view-branch" in result
    assert _paths(fake) == [REPO_PATH, ISSUE_PATH, GRAPHQL_PATH]


def test_graphql_connection_error_sends_nothing_more(
    fake: FakeGitHubApi, view: Any
) -> None:
    fake.route(
        "GET",
        ISSUE_PATH,
        200,
        _issue_payload(issue_dependencies_summary=_summary(1, 1)),
    )
    fake.route("POST", GRAPHQL_PATH, 200, _graphql(_raise_connection_error))

    result = view(number=5, include_linked_branches=True)

    assert "View issue" in result
    assert f"PR: {_UNKNOWN}" in result
    assert f"Linked branches: {_UNKNOWN}" in result
    assert f"Blocked by: {_UNKNOWN}" in result
    assert f"Blocking: {_UNKNOWN}" in result
    assert _paths(fake) == [REPO_PATH, ISSUE_PATH, GRAPHQL_PATH]


def test_swallowed_editor_connection_error_stops_graphql_and_cache(
    fake: FakeGitHubApi, view: Any
) -> None:
    fake.route(
        "GET",
        ISSUE_PATH,
        200,
        _issue_payload(
            body="### Base Branch\n\nfeature/x\n",
            user={"login": "stranger", "type": "User"},
            author_association="NONE",
        ),
    )

    def answer(request: Any) -> Any:
        if "editor" in request["query"]:
            raise RequestsConnectionError("connection refused")
        return _links_body()

    fake.route("POST", GRAPHQL_PATH, 200, answer)
    seeded = _cached_entry()
    _seed_cache(seeded)

    result = view(number=5)

    assert "View issue" in result
    assert f"PR: {_UNKNOWN}" in result
    assert fake.count("POST", GRAPHQL_PATH) == 1
    assert fake.count("GET", USER_PATH) == 0
    assert _read_cache()["issues"]["5"] == seeded


def test_comments_connection_error_returns_error(
    fake: FakeGitHubApi, view: Any
) -> None:
    fake.route("GET", ISSUE_PATH, 200, _issue_payload(comments=2))
    fake.fail("GET", COMMENTS_PATH, RequestsConnectionError("connection refused"))

    result = view(number=5)

    assert result.startswith("Error:")
    assert fake.count("POST", GRAPHQL_PATH) == 0


def test_graphql_rate_limit_renders_totals(fake: FakeGitHubApi, view: Any) -> None:
    fake.route(
        "GET",
        ISSUE_PATH,
        200,
        _issue_payload(issue_dependencies_summary=_summary(2, 0)),
    )
    fake.route(
        "POST",
        GRAPHQL_PATH,
        200,
        _graphql({"data": None, "errors": [{"type": "RATE_LIMITED", "message": "x"}]}),
    )

    result = view(number=5)

    assert "Blocked by: 2 total" in result
    assert "Blocking:" not in result
    assert f"PR: {_UNKNOWN}" in result


def test_partial_graphql_answer(fake: FakeGitHubApi, view: Any) -> None:
    fake.route(
        "GET",
        ISSUE_PATH,
        200,
        _issue_payload(issue_dependencies_summary=_summary(1, 1)),
    )
    body = _links_body(
        _links_issue(blockedBy=None, blocking={"nodes": [_ref(9)]}),
        errors=[{"type": "FORBIDDEN", "path": ["repository", "issue", "blockedBy"]}],
    )
    fake.route("POST", GRAPHQL_PATH, 200, _graphql(body))

    result = view(number=5)

    assert f"Blocked by: {_UNKNOWN}" in result
    assert "Blocking: #9 (open)" in result


def test_partial_graphql_answer_null_prs(fake: FakeGitHubApi, view: Any) -> None:
    body = _links_body(
        _links_issue(closedByPullRequestsReferences=None),
        errors=[
            {
                "type": "FORBIDDEN",
                "path": ["repository", "issue", "closedByPullRequestsReferences"],
            }
        ],
    )
    fake.route("POST", GRAPHQL_PATH, 200, _graphql(body))

    result = view(number=5, include_linked_branches=True)

    assert f"PR: {_UNKNOWN}" in result
    assert "Linked branches: 5-view-branch" in result


@pytest.mark.parametrize(
    ("listed", "expected"),
    [
        ([_ref(3)], "Blocked by: #3 (open) (+2 not readable)"),
        ([], "Blocked by: none readable (3 total)"),
    ],
    ids=["one-readable", "none-readable"],
)
def test_unreadable_blockers(
    fake: FakeGitHubApi, view: Any, listed: list[Any], expected: str
) -> None:
    fake.route(
        "GET",
        ISSUE_PATH,
        200,
        _issue_payload(issue_dependencies_summary=_summary(3, 0)),
    )
    body = _links_body(_links_issue(blockedBy={"nodes": listed}))
    fake.route("POST", GRAPHQL_PATH, 200, _graphql(body))

    result = view(number=5)

    assert expected in result


def test_existing_older_cache_entry_is_updated(
    fake: FakeGitHubApi,
    view: Any,  # pylint: disable=unused-argument
) -> None:
    _seed_cache(_cached_entry())

    view(number=5)

    entry = _read_cache()["issues"]["5"]
    assert entry["title"] == "View issue"
    assert entry["updated_at"] == "2026-01-02T00:00:00+00:00"


def test_missing_cache_entry_is_not_created(
    fake: FakeGitHubApi,
    view: Any,  # pylint: disable=unused-argument
) -> None:
    view(number=5)

    path = _cache_path()
    assert not path.exists() or "5" not in _read_cache().get("issues", {})


def test_traffic_log_lines_name_the_tool(
    fake: FakeGitHubApi,
    view: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    log_dir = tmp_path / "traffic"
    monkeypatch.setattr("mcp_workspace.config.get_traffic_log_dir", lambda: log_dir)
    fake.route("GET", ISSUE_PATH, 200, _issue_payload(comments=2))

    view(number=5)

    files = list(log_dir.iterdir())
    assert len(files) == 1
    lines = files[0].read_text(encoding="utf-8").splitlines()
    assert len(lines) == len(fake.calls) == 4
    assert all("github_issue_view" in line for line in lines)
