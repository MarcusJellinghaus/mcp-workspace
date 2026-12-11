"""Tests for the repo-wide run listing and the run marker in the ci / alerts fingerprints."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import Mock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.caching._pr_fetch import (
    _fetch_run_markers,
    _valid_snapshot,
)
from mcp_workspace.github_operations.caching.errors import GitHubRateLimitError

from ._pr_cache_test_helpers import (
    _RUN_UPDATED,
    _age_snapshot,
    _Env,
    _issue,
    _one_run,
    _open_pr,
    _path,
    _rate_limit,
    _read,
    _run,
    _server_error,
)

_FETCH_ALERTS = (
    "mcp_workspace.github_operations._pr_feedback_sources.fetch_code_scanning_alerts"
)
_URL = "https://api.github.com/repos/o/r"
_LATER = "2026-10-27T09:30:00Z"


@pytest.fixture(name="fetch_alerts")
def _fetch_alerts() -> Iterator[Mock]:
    with patch(_FETCH_ALERTS, return_value=[]) as mock:
        yield mock


def _payload(*runs: dict[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:
    return {}, {"total_count": len(runs), "workflow_runs": list(runs)}


def _listing_repo(*responses: Any) -> Mock:
    repo = Mock()
    repo.url = _URL
    repo.requester.requestJsonAndCheck.side_effect = list(responses)
    return repo


def _write_runs(runs: Any) -> None:
    data = _read()
    data["snapshot"]["runs"] = runs
    _path().write_text(json.dumps(data), encoding="utf-8")


def _listings(env: _Env) -> int:
    count: int = env.repo.requester.requestJsonAndCheck.call_count
    return count


class TestFetchRunMarkers:
    """Tests for the undecorated _fetch_run_markers."""

    def test_two_requests_max_updated_at_per_sha_and_branch(self) -> None:
        repo = _listing_repo(
            _payload(
                {
                    "head_sha": "a",
                    "head_branch": "x",
                    "updated_at": "2026-01-01T00:01Z",
                },
                {
                    "head_sha": "a",
                    "head_branch": "y",
                    "updated_at": "2026-01-01T00:03Z",
                },
                {
                    "head_sha": "b",
                    "head_branch": "x",
                    "updated_at": "2026-01-01T00:02Z",
                },
                {"head_sha": "c", "head_branch": "z"},
                {"head_branch": "w", "updated_at": "2026-01-01T00:04Z"},
            ),
            _payload(
                {
                    "head_sha": "b",
                    "head_branch": "x",
                    "updated_at": "2026-01-01T00:05Z",
                },
                {
                    "head_sha": "a",
                    "head_branch": "y",
                    "updated_at": "2026-01-01T00:00Z",
                },
            ),
        )

        markers = _fetch_run_markers(repo)

        assert markers == {
            "by_sha": {"a": "2026-01-01T00:03Z", "b": "2026-01-01T00:05Z"},
            "by_branch": {
                "x": "2026-01-01T00:05Z",
                "y": "2026-01-01T00:03Z",
                "w": "2026-01-01T00:04Z",
            },
        }
        calls = repo.requester.requestJsonAndCheck.call_args_list
        assert [(c.args, c.kwargs) for c in calls] == [
            (
                ("GET", f"{_URL}/actions/runs"),
                {"parameters": {"per_page": 100, "exclude_pull_requests": "true"}},
            ),
            (
                ("GET", f"{_URL}/actions/runs"),
                {
                    "parameters": {
                        "per_page": 100,
                        "exclude_pull_requests": "true",
                        "status": "in_progress",
                    }
                },
            ),
        ]
        assert all("head_sha" not in c.kwargs["parameters"] for c in calls)
        repo.get_workflow_runs.assert_not_called()

    def test_error_propagates(self) -> None:
        repo = _listing_repo(_server_error())
        with pytest.raises(GithubException):
            _fetch_run_markers(repo)


class TestValidSnapshotRuns:
    """The optional runs key of a loaded snapshot."""

    def test_well_shaped_runs_kept(self) -> None:
        runs = {"by_sha": {"a": "t"}, "by_branch": {"x": "t"}}
        snapshot = _valid_snapshot(
            {"fetched_at": _RUN_UPDATED, "prs": {}, "base_tips": {}, "runs": runs}
        )
        assert snapshot is not None
        assert snapshot["runs"] == runs

    @pytest.mark.parametrize(
        "runs",
        [None, [], {"by_sha": []}, {"by_sha": {}}, {"by_sha": {}, "by_branch": None}],
        ids=["none", "list", "by-sha-list", "no-by-branch", "by-branch-none"],
    )
    def test_malformed_runs_omitted(self, runs: Any) -> None:
        snapshot = _valid_snapshot(
            {"fetched_at": _RUN_UPDATED, "prs": {}, "base_tips": {}, "runs": runs}
        )
        assert snapshot is not None
        assert "runs" not in snapshot


class TestCiFingerprint:
    """The head SHA's run marker in the ci / alerts fingerprints."""

    def test_rerun_seen_on_next_snapshot(self) -> None:
        env = _Env()
        env.runs = [_run("completed", "failure")]
        first = _one_run(env, "ci_status", _open_pr(), _issue())
        assert first["run"]["conclusion"] == "failure"

        env.runs = [_run(updated_at=_LATER)]
        _age_snapshot()
        second = _one_run(env, "ci_status", _open_pr(), _issue())

        assert second["run"]["conclusion"] == "success"
        assert env.repo.get_workflow_runs.call_count == 2

    def test_unchanged_marker_served_from_cache(self) -> None:
        env = _Env()
        _one_run(env, "ci_status", _open_pr(), _issue())
        _age_snapshot()
        _one_run(env, "ci_status", _open_pr(), _issue())
        assert env.repo.get_workflow_runs.call_count == 1
        assert _listings(env) == 4

    def test_change_within_window_not_seen(self) -> None:
        env = _Env()
        env.runs = [_run("completed", "failure")]
        _one_run(env, "ci_status", _open_pr(), _issue())
        env.runs = [_run(updated_at=_LATER)]
        second = _one_run(env, "ci_status", _open_pr(), _issue())
        assert second["run"]["conclusion"] == "failure"
        assert env.repo.get_workflow_runs.call_count == 1
        assert _listings(env) == 2

    def test_head_not_in_listing_fp_ends_with_none(self) -> None:
        env = _Env()
        env.runs = [_run(head_sha="other", head_branch="other")]
        _one_run(env, "ci_status", _open_pr(), _issue())
        assert _read()["results"]["5"]["ci"]["fp"] == [
            _issue()["updated_at"],
            "sha5",
            None,
        ]
        _age_snapshot()
        _one_run(env, "ci_status", _open_pr(), _issue())
        assert env.repo.get_workflow_runs.call_count == 1

    @pytest.mark.usefixtures("fetch_alerts")
    def test_ci_and_alerts_share_fp(self) -> None:
        env = _Env()
        _one_run(env, "alerts", _open_pr(), _issue())
        slots = _read()["results"]["5"]
        assert slots["ci"]["fp"] == slots["alerts"]["fp"]
        assert slots["ci"]["fp"] == [_issue()["updated_at"], "sha5", _RUN_UPDATED]

    @pytest.mark.usefixtures("fetch_alerts")
    def test_off_page_rerun_drops_old_failure(self) -> None:
        env = _Env()
        listed: list[dict[str, Any]] = []
        env.repo.requester.requestJsonAndCheck.side_effect = lambda *_a, **_kw: (
            _payload(*listed)
        )

        env.runs = [_run("completed", "failure")]
        _one_run(env, "alerts", _open_pr(), _issue())
        slots = _read()["results"]["5"]
        assert slots["ci"]["fp"][-1] is None
        assert "alerts" in slots

        env.runs = [_run("in_progress", None, updated_at=_LATER)]
        listed[:] = [{"head_sha": "sha5", "head_branch": "5-x", "updated_at": _LATER}]
        _age_snapshot()
        _one_run(env, "ci_status", _open_pr(), _issue())
        slots = _read()["results"].get("5", {})
        assert "ci" not in slots
        assert "alerts" not in slots

        env.runs = [_run(updated_at=_LATER)]
        listed.clear()
        _age_snapshot()
        third = _one_run(env, "ci_status", _open_pr(), _issue())

        assert third["run"]["conclusion"] == "success"
        assert env.repo.get_workflow_runs.call_count == 3

    def test_alerts_refetched_after_rerun(self, fetch_alerts: Mock) -> None:
        env = _Env()
        _one_run(env, "alerts", _open_pr(), _issue())
        env.runs = [_run(updated_at=_LATER)]
        _age_snapshot()
        _one_run(env, "alerts", _open_pr(), _issue())
        assert fetch_alerts.call_count == 2


class TestListingCost:
    """When runs are listed, and how often."""

    def test_list_only_callers_never_list_runs(self) -> None:
        env = _Env()
        cache = env.load()
        cache.find_pr("5-x")
        cache.open_prs()
        cache.save()
        env.repo.requester.requestJsonAndCheck.assert_not_called()
        assert "runs" not in _read()["snapshot"]

    def test_listed_once_per_snapshot(self) -> None:
        env = _Env([1, 2])
        cache = env.load()
        cache.ci_status(_open_pr(1), _issue(1))
        cache.ci_status(_open_pr(2), _issue(2))
        cache.save()
        assert _listings(env) == 2

        cache = env.load()
        cache.ci_status(_open_pr(1), _issue(1))
        cache.ci_status(_open_pr(2), _issue(2))
        cache.save()
        assert _listings(env) == 2

    def test_loaded_snapshot_without_runs_listed_and_saved(self) -> None:
        env = _Env()
        cache = env.load()
        cache.find_pr("5-x")
        cache.save()
        fetched_at = _read()["snapshot"]["fetched_at"]

        cache = env.load()
        cache.ci_status(_open_pr(), _issue())
        cache.save()

        assert env.repo.get_pulls.call_count == 1
        assert _listings(env) == 2
        snapshot = _read()["snapshot"]
        assert snapshot["fetched_at"] == fetched_at
        assert snapshot["runs"]["by_sha"] == {"sha5": _RUN_UPDATED}
        assert snapshot["runs"]["by_branch"] == {"5-x": _RUN_UPDATED}

    @pytest.mark.parametrize("runs", [[], {"by_sha": []}], ids=["list", "by-sha-list"])
    def test_malformed_runs_on_disk_relisted(self, runs: Any) -> None:
        env = _Env()
        cache = env.load()
        cache.find_pr("5-x")
        cache.save()
        _write_runs(runs)

        cache = env.load()
        cache.ci_status(_open_pr(), _issue())
        cache.save()

        assert env.repo.get_pulls.call_count == 1
        assert _listings(env) == 2
        assert _read()["snapshot"]["runs"]["by_sha"] == {"sha5": _RUN_UPDATED}


class TestTieMerge:
    """Two runs on the same snapshot keep each other's runs and tips."""

    def test_runs_and_tips_both_kept(self) -> None:
        env = _Env()
        cache = env.load()
        cache.find_pr("5-x")
        cache.save()

        lister = env.load()
        tipper = env.load()
        lister.ci_status(_open_pr(), _issue())
        tipper.base_tip("develop")
        lister.save()
        tipper.save()

        snapshot = _read()["snapshot"]
        assert snapshot["runs"]["by_sha"] == {"sha5": _RUN_UPDATED}
        assert snapshot["base_tips"] == {"develop": "tip-main"}

    def test_disk_runs_win(self) -> None:
        env = _Env()
        cache = env.load()
        cache.find_pr("5-x")
        cache.save()

        cache = env.load()
        cache.ci_status(_open_pr(), _issue())
        disk_runs = {"by_sha": {"sha5": "disk"}, "by_branch": {}}
        _write_runs(disk_runs)
        cache.save()

        assert _read()["snapshot"]["runs"] == disk_runs


class TestRateLimit:
    """A rate limit from the listing disables save()."""

    def test_raises_and_save_is_noop(self) -> None:
        env = _Env()
        env.repo.requester.requestJsonAndCheck.side_effect = _rate_limit()
        cache = env.load()
        cache.find_pr("5-x")
        with pytest.raises(GitHubRateLimitError):
            cache.ci_status(_open_pr(), _issue())
        cache.save()
        assert not _path().exists()
        env.repo.get_workflow_runs.assert_not_called()
