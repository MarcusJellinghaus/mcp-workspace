"""Tests for PullRequestCache's PR-only fingerprints and for bypassing cached results."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from unittest.mock import Mock, patch

import pytest

from ._pr_cache_test_helpers import (
    _PR_UPDATED,
    _Env,
    _issue,
    _one_run,
    _open_pr,
    _read,
)

_FETCH = (
    "mcp_workspace.github_operations._pr_feedback_sources.fetch_code_scanning_alerts"
)

_Counter = Callable[[_Env, Mock], int]


@pytest.fixture(name="fetch")
def _fetch() -> Iterator[Mock]:
    with patch(_FETCH, return_value=[]) as mock:
        yield mock


_SLOTS: list[tuple[str, str, _Counter]] = [
    (
        "mergeable_state",
        "mergeable_state",
        lambda env, _fetch: env.repo.get_pull.call_count,
    ),
    ("ci_status", "ci", lambda env, _fetch: env.repo.get_workflow_runs.call_count),
    ("alerts", "alerts", lambda _env, fetch: fetch.call_count),
    (
        "feedback",
        "feedback",
        lambda env, _fetch: env.manager._collect_pr_feedback.call_count,
    ),
]


@pytest.mark.parametrize(
    ("method", "slot", "counter"), _SLOTS, ids=[s[0] for s in _SLOTS]
)
class TestPrOnlyFingerprint:
    """Slot methods called without an issue fingerprint the PR's ``updated_at``."""

    def test_cached_without_issue(
        self, method: str, slot: str, counter: _Counter, fetch: Mock
    ) -> None:
        env = _Env()
        _one_run(env, method, _open_pr(), None)
        _one_run(env, method, _open_pr(), None)
        assert counter(env, fetch) == 1
        assert _read()["results"]["5"][slot]["fp"][0] == _PR_UPDATED

    def test_pr_updated_at_change_refetches(
        self, method: str, slot: str, counter: _Counter, fetch: Mock
    ) -> None:
        del slot
        env = _Env()
        _one_run(env, method, _open_pr(), None)
        _one_run(env, method, _open_pr(updated_at="later"), None)
        assert counter(env, fetch) == 2

    def test_with_and_without_issue_replace_each_other(
        self, method: str, slot: str, counter: _Counter, fetch: Mock
    ) -> None:
        del slot
        env = _Env()
        _one_run(env, method, _open_pr(), _issue())
        _one_run(env, method, _open_pr(), None)
        _one_run(env, method, _open_pr(), _issue())
        assert counter(env, fetch) == 3


def test_feedback_fp_is_pr_updated_at_twice() -> None:
    env = _Env()
    _one_run(env, "feedback", _open_pr(), None)
    assert _read()["results"]["5"]["feedback"]["fp"] == [_PR_UPDATED, _PR_UPDATED]


def test_alerts_without_issue_final_and_ci_fetched_once(fetch: Mock) -> None:
    env = _Env()
    cache = env.load()
    pr = _open_pr()
    cache.ci_status(pr)
    result = cache.alerts(pr)
    assert result["final"] is True
    assert env.repo.get_workflow_runs.call_count == 1
    fetch.assert_called_once_with(env.manager, 5)
