"""Tests for IssueManager.get_issue_for_view: one issue load, comments on demand."""

from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from mcp_workspace.github_operations.base_manager import IssueIdentityMismatchError
from mcp_workspace.github_operations.issues import IssueManager
from mcp_workspace.github_operations.issues.types import CommentData
from tests._fake_github_api import FakeGitHubApi

API = "https://api.github.com"
REPO_PATH = "/repos/owner/repo"
ISSUE_PATH = f"{REPO_PATH}/issues/5"
COMMENTS_PATH = f"{ISSUE_PATH}/comments"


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


def _comment_payload(comment_id: int, body: str) -> dict[str, Any]:
    return {
        "id": comment_id,
        "body": body,
        "user": {"login": "commenter", "type": "User"},
        "created_at": "2026-01-03T00:00:00Z",
        "updated_at": "2026-01-04T00:00:00Z",
        "html_url": f"https://github.com/owner/repo/issues/5#issuecomment-{comment_id}",
        "url": f"{API}{REPO_PATH}/issues/comments/{comment_id}",
        "author_association": "CONTRIBUTOR",
    }


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeGitHubApi:
    """Fake GitHub API answering the repo and an empty comment list."""
    api = FakeGitHubApi()
    api.route("GET", REPO_PATH, 200, _repo_payload())
    api.route(
        "GET",
        COMMENTS_PATH,
        200,
        [_comment_payload(11, "first"), _comment_payload(12, "second")],
    )
    api.install(monkeypatch)
    return api


def _manager() -> IssueManager:
    return IssueManager(repo_url="https://github.com/owner/repo", github_token="t")


def _paths(api: FakeGitHubApi) -> list[str]:
    return [urlsplit(url).path for _verb, url in api.calls]


def test_no_comments_skips_comment_request(fake: FakeGitHubApi) -> None:
    fake.route("GET", ISSUE_PATH, 200, _issue_payload(comments=0))

    data, comments = _manager().get_issue_for_view(5, include_comments=True)

    assert data["number"] == 5
    assert data["title"] == "View issue"
    assert comments == []
    assert _paths(fake) == [REPO_PATH, ISSUE_PATH]


def test_comments_fetched_once_with_page_size(fake: FakeGitHubApi) -> None:
    fake.route("GET", ISSUE_PATH, 200, _issue_payload(comments=2))

    _data, comments = _manager().get_issue_for_view(5, include_comments=True)

    assert comments == [
        CommentData(
            id=11,
            body="first",
            user="commenter",
            created_at="2026-01-03T00:00:00+00:00",
            updated_at="2026-01-04T00:00:00+00:00",
            url="https://github.com/owner/repo/issues/5#issuecomment-11",
            author_association="CONTRIBUTOR",
        ),
        CommentData(
            id=12,
            body="second",
            user="commenter",
            created_at="2026-01-03T00:00:00+00:00",
            updated_at="2026-01-04T00:00:00+00:00",
            url="https://github.com/owner/repo/issues/5#issuecomment-12",
            author_association="CONTRIBUTOR",
        ),
    ]
    assert fake.count("GET", ISSUE_PATH) == 1
    assert fake.count("GET", COMMENTS_PATH) == 1
    comment_url = next(
        url for _verb, url in fake.calls if urlsplit(url).path == COMMENTS_PATH
    )
    assert parse_qs(urlsplit(comment_url).query)["per_page"] == ["100"]


def test_include_comments_false_skips_comment_request(fake: FakeGitHubApi) -> None:
    fake.route("GET", ISSUE_PATH, 200, _issue_payload(comments=2))

    _data, comments = _manager().get_issue_for_view(5, include_comments=False)

    assert comments == []
    assert fake.count("GET", COMMENTS_PATH) == 0


def test_missing_comment_count_fetches_comments(fake: FakeGitHubApi) -> None:
    payload = _issue_payload()
    del payload["comments"]
    fake.route("GET", ISSUE_PATH, 200, payload)

    _data, comments = _manager().get_issue_for_view(5, include_comments=True)

    assert [c["id"] for c in comments] == [11, 12]
    assert fake.count("GET", COMMENTS_PATH) == 1
    assert fake.count("GET", ISSUE_PATH) == 1


def test_transferred_issue_raises_identity_mismatch(fake: FakeGitHubApi) -> None:
    fake.route(
        "GET",
        ISSUE_PATH,
        200,
        _issue_payload(
            repository_url=f"{API}/repos/other/place",
            html_url="https://github.com/other/place/issues/5",
        ),
    )

    with pytest.raises(IssueIdentityMismatchError, match="transferred"):
        _manager().get_issue_for_view(5, include_comments=True)
    assert fake.count("GET", COMMENTS_PATH) == 0


def test_pull_request_number_is_returned(fake: FakeGitHubApi) -> None:
    fake.route(
        "GET",
        ISSUE_PATH,
        200,
        _issue_payload(pull_request={"url": f"{API}{REPO_PATH}/pulls/5"}),
    )

    data, comments = _manager().get_issue_for_view(5, include_comments=True)

    assert data["number"] == 5
    assert comments == []
