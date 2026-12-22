"""Request counts and the connection stop of github_subissue_list, on a fake GitHub API."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest
from requests.exceptions import ConnectionError as RequestsConnectionError

from mcp_workspace.github_operations.issues import IssueManager
from tests._fake_github_api import FakeGitHubApi
from tests.conftest import ToolMap

API = "https://api.github.com"
REPO_PATH = "/repos/owner/repo"
PARENT_PATH = f"{REPO_PATH}/issues/9"
GRAPHQL_PATH = "/graphql"
_ISSUE_MANAGER = "mcp_workspace.toolset.github_read.issue_manager"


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


def _parent_payload() -> dict[str, Any]:
    return {
        "id": 9,
        "number": 9,
        "title": "Epic",
        "body": "",
        "state": "open",
        "labels": [],
        "assignees": [],
        "user": {"login": "owner", "type": "User"},
        "html_url": "https://github.com/owner/repo/issues/9",
        "url": API + PARENT_PATH,
        "repository_url": API + REPO_PATH,
        "author_association": "OWNER",
    }


def _ref(number: int, state: str = "OPEN") -> dict[str, Any]:
    return {
        "number": number,
        "state": state,
        "repository": {"nameWithOwner": "owner/repo"},
    }


def _node(
    number: int, open_blockers: int = 0, blockers: list[Any] | None = None
) -> dict[str, Any]:
    return {
        "number": number,
        "title": f"Child {number}",
        "state": "OPEN",
        "repository": {"nameWithOwner": "owner/repo"},
        "author": {"__typename": "User", "login": "owner"},
        "authorAssociation": "OWNER",
        "issueDependenciesSummary": {"blockedBy": open_blockers},
        "blockedBy": {"nodes": blockers or []},
    }


def _rows_body(nodes: list[Any]) -> dict[str, Any]:
    return {"data": {"repository": {"issue": {"subIssues": {"nodes": nodes}}}}}


_CHAIN = [_node(2, 1, [_ref(1)]), _node(1)]


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeGitHubApi:
    """Fake GitHub API answering the repo, parent #9 and the sub-issue query."""
    api = FakeGitHubApi()
    api.route("GET", REPO_PATH, 200, _repo_payload())
    api.route("GET", PARENT_PATH, 200, _parent_payload())
    api.route("POST", GRAPHQL_PATH, 200, _rows_body(_CHAIN))
    api.install(monkeypatch)
    return api


def _new_manager() -> IssueManager:
    return IssueManager(repo_url="https://github.com/owner/repo", github_token="t")


@pytest.fixture
def subissues(tools: ToolMap) -> Iterator[Any]:
    """Call github_subissue_list with a fresh real IssueManager per call."""
    with patch(_ISSUE_MANAGER, side_effect=lambda *_args: _new_manager()):
        yield tools["github_subissue_list"]


def _paths(api: FakeGitHubApi) -> list[str]:
    return [urlsplit(url).path for _verb, url in api.calls]


@pytest.mark.parametrize("order", ["epic", "work"])
def test_two_requests_plus_repo_on_first_use(
    fake: FakeGitHubApi, subissues: Any, order: str
) -> None:
    result = subissues(parent_number=9, order=order)

    assert "#2  open  [blocked by #1]" in result
    assert _paths(fake) == [REPO_PATH, PARENT_PATH, GRAPHQL_PATH]

    fake.calls.clear()
    subissues(parent_number=9, order=order)

    assert _paths(fake) == [PARENT_PATH, GRAPHQL_PATH]


def test_parent_connection_error_sends_no_graphql(
    fake: FakeGitHubApi, subissues: Any
) -> None:
    fake.fail("GET", PARENT_PATH, RequestsConnectionError("connection refused"))

    result = subissues(parent_number=9)

    assert result.startswith("Error:")
    assert "network error" in result
    assert fake.count("POST", GRAPHQL_PATH) == 0


def test_repo_connection_error_sends_nothing_more(
    fake: FakeGitHubApi, subissues: Any
) -> None:
    fake.fail("GET", REPO_PATH, RequestsConnectionError("connection refused"))

    result = subissues(parent_number=9)

    assert result.startswith("Error: Could not access repository")
    assert _paths(fake) == [REPO_PATH]


def test_graphql_rate_limit_returns_rate_limit_message(
    fake: FakeGitHubApi, subissues: Any
) -> None:
    fake.route(
        "POST",
        GRAPHQL_PATH,
        200,
        {"data": None, "errors": [{"type": "RATE_LIMITED", "message": "x"}]},
    )

    result = subissues(parent_number=9, order="work")

    assert result == "GitHub `graphql` rate limit exhausted"
    assert "degraded" not in result


def test_unreadable_blocker_shows_readable_ref_and_count(
    fake: FakeGitHubApi, subissues: Any
) -> None:
    fake.route("POST", GRAPHQL_PATH, 200, _rows_body([_node(5, 2, [_ref(3)])]))

    result = subissues(parent_number=9)

    assert result == "#5  open  [blocked by #3 (+1 not readable)]  Child 5"
