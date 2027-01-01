"""Tests for the incremental issue list's conditional request (``list_etag``)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from github import Github
from github.GithubException import GithubException, RateLimitExceededException

from mcp_workspace.github_operations.caching.errors import GitHubRateLimitError
from mcp_workspace.github_operations.issues import IssueData, IssueManager
from mcp_workspace.github_operations.issues._cache_io import (
    _load_cache_file,
    _save_cache_file,
    merge_into_cache_file,
)
from mcp_workspace.github_operations.issues.cache import (
    CACHE_SCHEMA_VERSION,
    get_all_cached_issues,
)
from mcp_workspace.utils.repo_identifier import RepoIdentifier

_CACHE = "mcp_workspace.github_operations.issues.cache"
_NOW = datetime(2025, 12, 31, 12, 0, 0, tzinfo=UTC)
_CURSOR = "2025-12-31T09:00:00+00:00"
_REPO_URL = "https://api.github.com/repos/test/repo"


def _payload(number: int, **changes: Any) -> dict[str, Any]:
    """One complete item of the issue list answer."""
    payload = {
        "number": number,
        "title": f"Issue {number}",
        "body": "body",
        "state": "open",
        "labels": [{"name": "bug"}],
        "assignees": [],
        "user": {"login": "testuser"},
        "created_at": "2025-12-31T08:00:00Z",
        "updated_at": "2025-12-31T09:00:00Z",
        "url": f"{_REPO_URL}/issues/{number}",
        "html_url": f"https://github.com/test/repo/issues/{number}",
        "locked": False,
        "author_association": "OWNER",
    }
    return {**payload, **changes}


class _Env:
    """A real IssueManager over a mock repository, polling a real cache file.

    The requester answers like GitHub: 304 for the current ETag.
    """

    def __init__(self, cache_file: Path) -> None:
        self.cache_file = cache_file
        self.now = _NOW
        self.etag = '"1"'
        self.items: Any = [_payload(1)]
        self.link: str | None = None
        self.error: Exception | None = None
        self.sent: list[tuple[str, str | None]] = []
        self.parameters: list[dict[str, Any] | None] = []
        self.answers: list[int] = []
        self.manager = IssueManager(
            repo_url="https://github.com/test/repo.git", github_token="t"
        )
        self.repo = Mock()
        self.repo.full_name = "test/repo"
        self.repo.url = _REPO_URL
        # A real requester, so Issue objects can be built from the answer.
        # Set through configure_mock: pylint applies a plain assignment to the
        # `requester` of other mocks too and reports no-member in unrelated tests.
        self.repo.configure_mock(
            requester=Github().requester,
            **{"requester.requestJsonAndCheck": self._request},
        )
        self.repo.get_issues.return_value = []
        self.manager._repository = self.repo

    def _request(
        self,
        _verb: str,
        url: str,
        parameters: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[dict[str, str], Any]:
        if url != f"{_REPO_URL}/issues":
            return {}, []  # a further page
        sent = (headers or {}).get("If-None-Match")
        since = (parameters or {}).get("since", "")
        self.sent.append((since, sent))
        self.parameters.append(parameters)
        if self.error is not None:
            raise self.error
        if sent == self.etag:
            self.answers.append(304)
            return {"etag": self.etag}, None
        self.answers.append(200)
        response = {"etag": self.etag}
        if self.link:
            response["link"] = self.link
        return response, self.items

    def seed(self, **changes: Any) -> None:
        """Write a cache that triggers an incremental refresh."""
        data: Any = {
            "last_checked": "2025-12-31T11:58:00+00:00",
            "last_full_refresh": "2025-12-31T11:00:00+00:00",
            "updates_covered_through": _CURSOR,
            "cached_at": {},
            "version": CACHE_SCHEMA_VERSION,
            "issues": {},
        }
        _save_cache_file(self.cache_file, {**data, **changes})

    def poll(self, force_refresh: bool = False) -> list[IssueData]:
        """Poll once, two minutes after the previous poll."""
        with (
            patch(f"{_CACHE}._get_cache_file_path", return_value=self.cache_file),
            patch(f"{_CACHE}.now_utc", return_value=self.now),
            patch(f"{_CACHE}.reread_blocked_issues", return_value=set()),
            patch(f"{_CACHE}.update_cache_links"),
        ):
            result = get_all_cached_issues(
                RepoIdentifier.from_full_name("test/repo"),
                self.manager,
                force_refresh=force_refresh,
            )
        self.now += timedelta(minutes=2)
        return result

    def saved(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(self.cache_file.read_text(encoding="utf-8"))
        return data

    def entry(self) -> tuple[str, dict[str, Any]]:
        """Return the one stored ``(url, entry)``."""
        ((url, entry),) = self.saved()["list_etag"].items()
        return url, entry


@pytest.fixture
def env(tmp_path: Path) -> _Env:
    environment = _Env(tmp_path / "cache.json")
    environment.seed()
    return environment


def test_200_stores_and_304_replays_the_list(env: _Env) -> None:
    with patch(
        "mcp_workspace.github_operations.issues._cache_io._save_cache_file",
        wraps=_save_cache_file,
    ) as save:
        first = env.poll()

    save.assert_called_once()
    url, entry = env.entry()
    assert url.startswith(f"{_REPO_URL}/issues?")
    assert entry["etag"] == '"1"'
    assert "expires_at" not in entry
    assert [i["number"] for i in entry["data"]] == [1]
    assert env.saved()["updates_covered_through"] == _CURSOR
    assert env.parameters[0] == {
        "state": "all",
        "since": env.sent[0][0],
        "per_page": 100,
    }
    assert env.sent[0][0].endswith("Z")

    assert env.poll() == first

    assert env.sent[1] == (env.sent[0][0], '"1"')
    assert env.answers == [200, 304]
    assert env.entry() == (url, entry)
    assert env.saved()["updates_covered_through"] == _CURSOR
    env.repo.get_issues.assert_not_called()


def test_moved_cursor_replaces_the_entry(env: _Env) -> None:
    env.items = [_payload(1, updated_at="2025-12-31T10:00:00Z")]
    env.poll()
    old_url, _ = env.entry()

    env.poll()

    assert env.sent[1][0] != env.sent[0][0]
    assert env.sent[1][1] is None
    assert env.entry()[0] != old_url


def test_200_with_a_new_etag_replaces_the_entry(env: _Env) -> None:
    env.poll()
    env.etag = '"2"'
    env.items = [_payload(1, title="Renamed")]

    assert [i["title"] for i in env.poll()] == ["Renamed"]

    assert env.sent[1][1] == '"1"'
    entry = env.entry()[1]
    assert (entry["etag"], entry["data"][0]["title"]) == ('"2"', "Renamed")


def test_empty_list_is_stored_and_replayed(env: _Env) -> None:
    env.items = []
    env.poll()
    assert env.entry()[1]["data"] == []

    env.poll()

    assert env.answers == [200, 304]
    env.repo.get_issues.assert_not_called()


def test_pull_requests_are_skipped(env: _Env) -> None:
    env.items = [_payload(1), _payload(2, pull_request={})]

    assert [i["number"] for i in env.poll()] == [1]


def test_replay_keeps_newer_link_fields(env: _Env) -> None:
    env.poll()
    assert not {"sub_issues", "blocked_by"} & env.entry()[1]["data"][0].keys()
    data: Any = env.saved()
    data["issues"]["1"].update(sub_issues=[], blocked_by=[])
    _save_cache_file(env.cache_file, data)

    issue = env.poll()[0]

    assert env.answers == [200, 304]
    assert (issue.get("sub_issues"), issue.get("blocked_by")) == ([], [])
    saved = env.saved()["issues"]["1"]
    assert (saved["sub_issues"], saved["blocked_by"]) == ([], [])


def test_consulted_allowlist_stores_no_entry(env: _Env) -> None:
    env.items = [
        _payload(
            1,
            body="### Base Branch\n\ndev",
            author_association="NONE",
            user={"login": "mallory"},
        )
    ]

    with patch(
        "mcp_workspace.config.get_trusted_commenters",
        return_value=frozenset({"mallory"}),
    ):
        issue = env.poll()[0]

    assert issue["base_branch"] == "dev"
    assert "list_etag" not in env.saved()


@pytest.mark.parametrize(
    "items, link",
    [
        ([_payload(1)] + [_payload(n, pull_request={}) for n in range(2, 101)], None),
        ([_payload(1)], f'<{_REPO_URL}/issues?page=2>; rel="next"'),
    ],
    ids=["full_page", "next_page"],
)
def test_longer_list_stores_no_entry(
    env: _Env, items: list[dict[str, Any]], link: str | None
) -> None:
    env.items, env.link = items, link

    assert [i["number"] for i in env.poll()] == [1]

    assert "list_etag" not in env.saved()


@pytest.mark.parametrize("force_refresh", [False, True], ids=["full", "forced"])
def test_full_refresh_drops_the_entry(env: _Env, force_refresh: bool) -> None:
    env.poll()
    if not force_refresh:
        env.now += timedelta(days=2)

    env.poll(force_refresh=force_refresh)

    assert "list_etag" not in env.saved()
    assert len(env.sent) == 1
    env.repo.get_issues.assert_called_once_with(state="open")


def test_broken_entry_uses_the_unconditional_call(env: _Env) -> None:
    env.poll()
    data: Any = env.saved()
    url = env.entry()[0]
    data["list_etag"][url]["data"] = [{"number": 1}]
    _save_cache_file(env.cache_file, data)

    env.poll()

    assert len(env.sent) == 1
    env.repo.get_issues.assert_called_once()
    assert "list_etag" not in env.saved()


def test_non_list_answer_uses_the_unconditional_call(env: _Env) -> None:
    env.items = {"unexpected": True}

    env.poll()

    env.repo.get_issues.assert_called_once()
    assert "list_etag" not in env.saved()


def test_rate_limit_raises(env: _Env) -> None:
    env.error = RateLimitExceededException(
        403, {"message": "API rate limit exceeded"}, {}
    )

    with pytest.raises(GitHubRateLimitError):
        env.poll()


def test_failed_request_keeps_the_stored_entry(env: _Env) -> None:
    first = env.poll()
    before = env.entry()
    env.error = GithubException(500, {"message": "error"}, {})

    assert env.poll() == first

    assert env.entry() == before
    env.repo.get_issues.assert_not_called()


def test_old_cache_file_loads_without_list_etag(env: _Env) -> None:
    assert "list_etag" not in _load_cache_file(env.cache_file)


def test_save_without_metadata_keeps_list_etag(env: _Env) -> None:
    env.poll()
    before = env.entry()

    assert merge_into_cache_file(
        env.cache_file, {"1": None}, {}, loaded=env.saved()["issues"]
    )

    assert env.entry() == before
