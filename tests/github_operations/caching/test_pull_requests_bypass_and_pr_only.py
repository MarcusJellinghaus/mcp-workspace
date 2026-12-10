"""Tests for PullRequestCache's PR-only fingerprints and for bypassing cached results."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from unittest.mock import Mock, patch

import pytest

from mcp_workspace.github_operations.caching.errors import GitHubRateLimitError
from mcp_workspace.github_operations.caching.pull_requests import PullRequestCache
from mcp_workspace.github_operations.issues import events_mixin

from ._pr_cache_test_helpers import (
    _PR_UPDATED,
    _Env,
    _event,
    _issue,
    _one_run,
    _open_pr,
    _rate_limit,
    _read,
    _run,
)

_FETCH = (
    "mcp_workspace.github_operations._pr_feedback_sources.fetch_code_scanning_alerts"
)

_Counter = Callable[[_Env, Mock], int]


@pytest.fixture(name="fetch")
def _fetch() -> Iterator[Mock]:
    with patch(_FETCH, return_value=[]) as mock:
        yield mock


@pytest.fixture(name="list_events")
def _list_events(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Replace the issue events request; every call returns one labeled event."""
    mock = Mock(return_value=[_event()])
    monkeypatch.setattr(events_mixin, "_list_issue_events", mock)
    return mock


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


def _all_slots(cache: PullRequestCache, n: int) -> None:
    """Call every slot method for PR ``n`` with its issue."""
    pr, issue = _open_pr(n), _issue(n)
    cache.mergeable_state(pr, issue)
    cache.ci_status(pr, issue)
    cache.alerts(pr, issue)
    cache.feedback(pr, issue)
    cache.label_events(pr, issue)


class TestBypass:
    """``load(..., bypass_prs=...)`` ignores and replaces the given PRs' stored results."""

    def test_bypassed_pr_refetched_others_cached(
        self, fetch: Mock, list_events: Mock
    ) -> None:
        env = _Env([5, 6])
        cache = env.load()
        _all_slots(cache, 5)
        _all_slots(cache, 6)
        cache.save()
        env.repo.reset_mock()
        env.manager._collect_pr_feedback.reset_mock()
        fetch.reset_mock()
        list_events.reset_mock()

        cache = env.load(bypass_prs=frozenset({5}))
        _all_slots(cache, 5)
        _all_slots(cache, 6)
        cache.save()

        env.repo.get_pull.assert_called_once_with(5)
        env.repo.get_workflow_runs.assert_called_once_with(head_sha="sha5")
        fetch.assert_called_once_with(env.manager, 5)
        env.manager._collect_pr_feedback.assert_called_once_with(
            5, include_alerts=False
        )
        assert list_events.call_count == 1
        assert set(_read()["results"]["6"]) == {
            "mergeable_state",
            "ci",
            "alerts",
            "feedback",
            "label_events",
        }

    def test_fresh_results_served_by_later_normal_run(self) -> None:
        env = _Env()
        env.runs = [_run("completed", "failure")]
        _one_run(env, "ci_status", _open_pr(), _issue())
        env.runs = [_run()]

        cache = env.load(bypass_prs=frozenset({5}))
        bypassed = cache.ci_status(_open_pr(), _issue())
        cache.save()
        normal = _one_run(env, "ci_status", _open_pr(), _issue())

        assert bypassed["run"]["conclusion"] == "success"
        assert normal["run"]["conclusion"] == "success"
        assert env.repo.get_workflow_runs.call_count == 2

    def test_not_final_ci_drops_old_entry(self) -> None:
        env = _Env()
        env.runs = [_run("completed", "failure")]
        _one_run(env, "ci_status", _open_pr(), _issue())
        env.runs = [_run("in_progress", None)]

        cache = env.load(bypass_prs=frozenset({5}))
        cache.ci_status(_open_pr(), _issue())
        cache.save()

        assert "5" not in _read()["results"]
        _one_run(env, "ci_status", _open_pr(), _issue())
        assert env.repo.get_workflow_runs.call_count == 3

    def test_alerts_fetched_ci_fetched_once(self, fetch: Mock) -> None:
        env = _Env()
        _one_run(env, "alerts", _open_pr(), _issue())
        runs_before = env.repo.get_workflow_runs.call_count
        fetch_before = fetch.call_count

        cache = env.load(bypass_prs=frozenset({5}))
        cache.ci_status(_open_pr(), _issue())
        result = cache.alerts(_open_pr(), _issue())

        assert env.repo.get_workflow_runs.call_count == runs_before + 1
        assert fetch.call_count == fetch_before + 1
        assert result["final"] is True

    @staticmethod
    def _snapshot_runs(env: _Env, bypass_prs: frozenset[int]) -> None:
        """A normal snapshot run, then one with ``bypass_prs``, both within the window."""
        for prs in (frozenset(), bypass_prs):
            cache = env.load(bypass_prs=prs)
            assert cache.find_pr("5-x") is not None
            cache.base_tip("main")
            cache.save()

    def test_snapshot_forced_within_window(self) -> None:
        env = _Env()
        self._snapshot_runs(env, frozenset({5}))
        assert env.repo.get_pulls.call_count == 2
        assert env.repo.get_branch.call_count == 2

    def test_empty_bypass_does_not_force_snapshot(self) -> None:
        env = _Env()
        self._snapshot_runs(env, frozenset())
        assert env.repo.get_pulls.call_count == 1
        assert env.repo.get_branch.call_count == 1

    def test_rate_limit_save_is_noop(self) -> None:
        env = _Env()
        _one_run(env, "ci_status", _open_pr(), _issue())
        before = _read()
        env.repo.get_workflow_runs.side_effect = _rate_limit()

        cache = env.load(bypass_prs=frozenset({5}))
        with pytest.raises(GitHubRateLimitError):
            cache.ci_status(_open_pr(), _issue())
        cache.save()

        assert _read() == before
