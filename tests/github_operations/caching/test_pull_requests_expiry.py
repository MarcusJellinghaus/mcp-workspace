"""Tests for the short expiry of problem results in PullRequestCache."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.caching._pr_fetch import (
    _alerts_problem,
    _feedback_problem,
    _mergeable_problem,
)
from mcp_workspace.github_operations.pr_types import (
    AlertData,
    AlertsResult,
    ChangesRequestedData,
    PRFeedback,
    ReviewThreadData,
)
from mcp_workspace.utils.timezone_utils import parse_iso_timestamp, utc_now

from ._pr_cache_test_helpers import (
    _Env,
    _expire_slot,
    _feedback,
    _issue,
    _one_run,
    _open_pr,
    _read,
    _run,
)

_FETCH = (
    "mcp_workspace.github_operations._pr_feedback_sources.fetch_code_scanning_alerts"
)

_ALERT: AlertData = {
    "number": 1,
    "rule_id": "py/sql-injection",
    "rule_description": "SQL injection",
    "message": "Unsanitized input",
    "path": "src/a.py",
    "line": 12,
}

_THREAD: ReviewThreadData = {
    "path": "src/a.py",
    "line": 3,
    "author": "bob",
    "body": "fix this",
    "diff_hunk": "@@",
    "comment_id": 7,
    "thread_id": "T_1",
    "author_association": "MEMBER",
}

_CHANGES: ChangesRequestedData = {
    "author": "bob",
    "body": "no",
    "submitted_at": None,
    "author_association": "MEMBER",
}


def _with_thread() -> PRFeedback:
    feedback = _feedback()
    feedback["unresolved_threads"] = [_THREAD]
    return feedback


def _with_changes_requested() -> PRFeedback:
    feedback = _feedback()
    feedback["changes_requested"] = [_CHANGES]
    return feedback


@pytest.fixture(name="fetch")
def _fetch() -> Iterator[Mock]:
    with patch(_FETCH, return_value=[]) as mock:
        yield mock


def _expires_at(slot: str) -> datetime:
    return parse_iso_timestamp(_read()["results"]["5"][slot]["expires_at"])


def _assert_short(slot: str) -> None:
    assert _expires_at(slot) <= utc_now() + timedelta(minutes=10)


def _assert_long(slot: str) -> None:
    assert _expires_at(slot) > utc_now() + timedelta(hours=4)


class TestProblemPredicates:
    """Which values count as problems."""

    @pytest.mark.parametrize(
        ("state", "expected"),
        [
            ("blocked", True),
            ("clean", False),
            ("dirty", False),
            ("behind", False),
            ("unstable", True),
            ("draft", True),
            (None, False),
        ],
    )
    def test_mergeable_problem(self, state: str | None, expected: bool) -> None:
        assert _mergeable_problem(state) is expected

    @pytest.mark.parametrize(
        ("result", "expected"),
        [
            (AlertsResult(alerts=[_ALERT], skipped=None, final=True), True),
            (AlertsResult(alerts=[], skipped=None, final=True), False),
            (AlertsResult(alerts=[], skipped=403, final=True), False),
            (AlertsResult(alerts=[], skipped=404, final=True), False),
            (AlertsResult(alerts=[], skipped=None, final=False), False),
        ],
        ids=["open-alert", "none", "skip-403", "skip-404", "not-final"],
    )
    def test_alerts_problem(self, result: AlertsResult, expected: bool) -> None:
        assert _alerts_problem(result) is expected

    @pytest.mark.parametrize(
        ("feedback", "expected"),
        [
            (_with_thread(), True),
            (_with_changes_requested(), True),
            (_feedback(), False),
        ],
        ids=["unresolved-thread", "changes-requested", "comments-only"],
    )
    def test_feedback_problem(self, feedback: PRFeedback, expected: bool) -> None:
        assert _feedback_problem(feedback) is expected


class TestProblemExpiry:
    """Problem results are stored with the short expiry."""

    @pytest.mark.parametrize("state", ["blocked", "unstable", "draft"])
    def test_mergeable_problem(self, state: str) -> None:
        env = _Env()
        env.mergeable = state
        _one_run(env, "mergeable_state", _open_pr(), _issue())
        _assert_short("mergeable_state")

    def test_alerts_open(self, fetch: Mock) -> None:
        fetch.return_value = [_ALERT]
        _one_run(_Env(), "alerts", _open_pr(), _issue())
        _assert_short("alerts")

    @pytest.mark.parametrize(
        "make", [_with_thread, _with_changes_requested], ids=["thread", "changes"]
    )
    def test_feedback_problem(self, make: Callable[[], PRFeedback]) -> None:
        env = _Env()
        env.manager._collect_pr_feedback.side_effect = lambda *_a, **_kw: make()
        _one_run(env, "feedback", _open_pr(), _issue())
        _assert_short("feedback")


class TestCleanExpiry:
    """Clean results keep the long expiry."""

    @pytest.mark.parametrize("state", ["clean", "dirty", "behind"])
    def test_mergeable(self, state: str) -> None:
        env = _Env()
        env.mergeable = state
        _one_run(env, "mergeable_state", _open_pr(), _issue())
        _assert_long("mergeable_state")

    def test_alerts_none(self, fetch: Mock) -> None:
        fetch.return_value = []
        _one_run(_Env(), "alerts", _open_pr(), _issue())
        _assert_long("alerts")

    def test_alerts_skip(self, fetch: Mock) -> None:
        fetch.side_effect = GithubException(
            403, {"message": "Resource not accessible"}, {}
        )
        _one_run(_Env(), "alerts", _open_pr(), _issue())
        _assert_long("alerts")

    def test_feedback_comments_only(self) -> None:
        _one_run(_Env(), "feedback", _open_pr(), _issue())
        _assert_long("feedback")

    def test_ci_failure(self) -> None:
        env = _Env()
        env.runs = [_run("completed", "failure")]
        _one_run(env, "ci_status", _open_pr(), _issue())
        _assert_long("ci")


class TestRefetch:
    """An expired problem entry is fetched again; a clean one is served."""

    @pytest.mark.parametrize("state", ["blocked", "unstable", "draft"])
    def test_expired_problem_refetched(self, state: str) -> None:
        env = _Env()
        env.mergeable = state
        _one_run(env, "mergeable_state", _open_pr(), _issue())
        _expire_slot(5, "mergeable_state")
        _one_run(env, "mergeable_state", _open_pr(), _issue())
        assert env.repo.get_pull.call_count == 2

    def test_clean_served(self) -> None:
        env = _Env()
        _one_run(env, "mergeable_state", _open_pr(), _issue())
        _one_run(env, "mergeable_state", _open_pr(), _issue())
        assert env.repo.get_pull.call_count == 1
