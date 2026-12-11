"""Tests for PullRequestCache.branch_ci_status and the top-level branch_ci section."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any
from unittest.mock import Mock

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.caching._pr_fetch import (
    _fetch_ci_status,
    _valid_branch_ci,
)
from mcp_workspace.github_operations.caching.errors import GitHubRateLimitError
from mcp_workspace.utils.timezone_utils import format_for_cache, utc_now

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

_LATER = "2026-10-27T09:30:00Z"


def _branch_run(env: _Env, branch: str = "5-x") -> Any:
    """Load, call branch_ci_status, save."""
    cache = env.load()
    value = cache.branch_ci_status(branch)
    cache.save()
    return value


def _write_branch_ci(value: Any) -> None:
    data = _read()
    data["branch_ci"] = value
    _path().write_text(json.dumps(data), encoding="utf-8")


def _expires(delta: timedelta) -> str:
    return format_for_cache(utc_now() + delta)


def _entry(conclusion: str = "success") -> dict[str, Any]:
    return {
        "fp": [None],
        "value": {"run": {"conclusion": conclusion}, "jobs": []},
        "expires_at": _expires(timedelta(hours=1)),
    }


class TestFetchCiStatusByBranch:
    """Tests for _fetch_ci_status without a head SHA."""

    def test_lists_by_branch_and_keeps_newest_sha(self) -> None:
        new = _run(head_sha="new")
        new.id = 1
        new_failed = _run("completed", "failure", head_sha="new")
        new_failed.id = 2
        old = _run(head_sha="old")
        old.id = 3
        repo = Mock()
        repo.get_workflow_runs.return_value = [new, new_failed, old]

        status, final = _fetch_ci_status(repo, None, "5-x")

        repo.get_workflow_runs.assert_called_once_with(branch="5-x")
        assert final is True
        assert status["jobs"] == []
        assert status["run"]["run_ids"] == [1, 2]
        assert status["run"]["commit_sha"] == "new"
        assert status["run"]["branch"] == "5-x"
        assert status["run"]["conclusion"] == "failure"

    def test_no_runs(self) -> None:
        repo = Mock()
        repo.get_workflow_runs.return_value = []
        status, final = _fetch_ci_status(repo, None, "5-x")
        assert status == {"run": {}, "jobs": []}
        assert final is False


class TestValidBranchCi:
    """Tests for _valid_branch_ci."""

    @pytest.mark.parametrize("value", [None, [], "x", 1], ids=str)
    def test_non_dict_is_empty(self, value: Any) -> None:
        assert not _valid_branch_ci(value)

    def test_non_dict_entries_dropped(self) -> None:
        entry = _entry()
        assert _valid_branch_ci({"a": entry, "b": [], "c": None}) == {"a": entry}


class TestStoreAndReuse:
    """Which branch-CI results are stored, and when they are reused."""

    def test_final_stored_top_level_and_reused(self) -> None:
        env = _Env()
        first = _branch_run(env)
        assert first["run"]["conclusion"] == "success"
        data = _read()
        entry = data["branch_ci"]["5-x"]
        assert entry["fp"] == [_RUN_UPDATED]
        assert entry["value"] == first
        assert all("5-x" not in k for k in data["results"])

        second = _branch_run(env)
        _age_snapshot()
        third = _branch_run(env)

        assert second == first
        assert third == first
        assert env.repo.get_workflow_runs.call_count == 1

    def test_no_runs_stored_and_reused(self) -> None:
        env = _Env()
        env.runs = []
        first = _branch_run(env)
        assert first == {"run": {}, "jobs": []}
        assert _read()["branch_ci"]["5-x"]["fp"] == [None]
        _age_snapshot()
        assert _branch_run(env) == first
        assert env.repo.get_workflow_runs.call_count == 1

    @pytest.mark.parametrize(
        "runs",
        [
            [("in_progress", None)],
            [("queued", None)],
            [("completed", "failure"), ("in_progress", None)],
        ],
        ids=["in-progress", "queued", "failure-and-in-progress"],
    )
    def test_not_final_fetched_each_run(self, runs: list[tuple[str, Any]]) -> None:
        env = _Env()
        env.runs = [_run(status, conclusion) for status, conclusion in runs]
        _branch_run(env)
        assert "5-x" not in _read().get("branch_ci", {})
        _branch_run(env)
        assert env.repo.get_workflow_runs.call_count == 2

    def test_marker_change_fetched_again(self) -> None:
        env = _Env()
        env.runs = [_run("completed", "failure")]
        assert _branch_run(env)["run"]["conclusion"] == "failure"

        env.runs = [_run(updated_at=_LATER)]
        _age_snapshot()
        assert _branch_run(env)["run"]["conclusion"] == "success"
        assert env.repo.get_workflow_runs.call_count == 2
        assert _read()["branch_ci"]["5-x"]["fp"] == [_LATER]

    def test_off_page_rerun_drops_old_result(self) -> None:
        env = _Env()
        listed: list[dict[str, Any]] = []
        env.repo.requester.requestJsonAndCheck.side_effect = lambda *_a, **_kw: (
            {},
            {"workflow_runs": list(listed)},
        )

        env.runs = [_run("completed", "failure")]
        assert _branch_run(env)["run"]["conclusion"] == "failure"
        assert _read()["branch_ci"]["5-x"]["fp"] == [None]

        env.runs = [_run("in_progress", None, updated_at=_LATER)]
        listed[:] = [{"head_sha": "sha5", "head_branch": "5-x", "updated_at": _LATER}]
        _age_snapshot()
        _branch_run(env)
        assert "5-x" not in _read()["branch_ci"]

        env.runs = [_run(updated_at=_LATER)]
        listed.clear()
        _age_snapshot()
        third = _branch_run(env)

        assert third["run"]["conclusion"] == "success"
        assert env.repo.get_workflow_runs.call_count == 3

    def test_lists_by_branch_only(self) -> None:
        env = _Env()
        _branch_run(env)
        env.repo.get_workflow_runs.assert_called_once_with(branch="5-x")

    def test_newest_sha_only(self) -> None:
        env = _Env()
        new = _run(head_sha="new")
        new.id = 1
        old = _run("completed", "failure", head_sha="old")
        old.id = 2
        env.runs = [new, old]
        status = _branch_run(env)
        assert status["run"]["run_ids"] == [1]
        assert status["run"]["commit_sha"] == "new"
        assert status["run"]["conclusion"] == "success"


class TestSave:
    """The branch_ci section's own merge in save()."""

    def test_branch_only_run_saves_snapshot(self) -> None:
        env = _Env()
        _branch_run(env)
        data = _read()
        assert "5" in data["snapshot"]["prs"]
        assert "5-x" in data["branch_ci"]

    def test_clean_snapshot_still_saves_branch_entry(self) -> None:
        env = _Env()
        _one_run(env, "ci_status", _open_pr(), _issue())
        assert "runs" in _read()["snapshot"]

        _branch_run(env)

        assert env.repo.get_pulls.call_count == 1
        assert _read()["branch_ci"]["5-x"]["fp"] == [_RUN_UPDATED]

    def test_other_branch_on_disk_kept(self) -> None:
        env = _Env()
        _one_run(env, "ci_status", _open_pr(), _issue())
        other = _entry("failure")
        _write_branch_ci({"other": other})

        _branch_run(env)

        branch_ci = _read()["branch_ci"]
        assert branch_ci["other"] == other
        assert "5-x" in branch_ci

    def test_pr_only_run_keeps_disk_section(self) -> None:
        env = _Env()
        _branch_run(env)
        entry = _read()["branch_ci"]["5-x"]

        _age_snapshot()
        _one_run(env, "ci_status", _open_pr(), _issue())

        assert _read()["branch_ci"] == {"5-x": entry}

    def test_entry_survives_snapshot_without_pr(self) -> None:
        env = _Env(prs=[])
        _branch_run(env)
        data = _read()
        assert data["snapshot"]["prs"] == {}
        assert "5-x" in data["branch_ci"]

    def test_expired_disk_entry_dropped(self) -> None:
        env = _Env()
        _branch_run(env)
        data = _read()
        data["branch_ci"]["5-x"]["expires_at"] = _expires(-timedelta(seconds=1))
        _path().write_text(json.dumps(data), encoding="utf-8")

        _age_snapshot()
        _one_run(env, "ci_status", _open_pr(), _issue())

        assert _read()["branch_ci"] == {}

    def test_expired_entry_fetched_again(self) -> None:
        env = _Env()
        _branch_run(env)
        data = _read()
        data["branch_ci"]["5-x"]["expires_at"] = _expires(-timedelta(seconds=1))
        _path().write_text(json.dumps(data), encoding="utf-8")

        _branch_run(env)

        assert env.repo.get_workflow_runs.call_count == 2

    def test_bypass_prs_keeps_branch_entry(self) -> None:
        env = _Env()
        first = _branch_run(env)

        cache = env.load(bypass_prs=frozenset({5}))
        assert cache.branch_ci_status("5-x") == first
        cache.save()

        assert env.repo.get_workflow_runs.call_count == 1
        assert _read()["branch_ci"]["5-x"]["value"] == first

    @pytest.mark.parametrize("value", [[], {"5-x": []}], ids=["list", "entry-list"])
    def test_malformed_disk_section_ignored(self, value: Any) -> None:
        env = _Env()
        _one_run(env, "ci_status", _open_pr(), _issue())
        _write_branch_ci(value)

        _branch_run(env)

        assert env.repo.get_workflow_runs.call_count == 2
        entry = _read()["branch_ci"]["5-x"]
        assert entry["fp"] == [_RUN_UPDATED]
        assert entry["value"]["run"]["conclusion"] == "success"


class TestErrors:
    """Fetch errors store nothing."""

    def test_rate_limit_raises_and_save_is_noop(self) -> None:
        env = _Env()
        env.repo.get_workflow_runs.side_effect = _rate_limit()
        cache = env.load()
        with pytest.raises(GitHubRateLimitError):
            cache.branch_ci_status("5-x")
        cache.save()
        assert not _path().exists()

    def test_server_error_propagates_nothing_stored(self) -> None:
        env = _Env()
        env.repo.get_workflow_runs.side_effect = _server_error()
        cache = env.load()
        with pytest.raises(GithubException):
            cache.branch_ci_status("5-x")
        cache.save()
        assert not _read()["branch_ci"]
