"""Tests for PullRequestCache's conditional requests (``etags`` section)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from mcp_workspace.github_operations.caching.errors import GitHubRateLimitError

from ._pr_cache_test_helpers import _age_snapshot, _Env, _path, _rate_limit, _read

_BRANCHES = "https://api.github.com/repos/o/r/branches"
_MAIN = f"{_BRANCHES}/main"
_RUNS = (
    "https://api.github.com/repos/o/r/actions/runs"
    "?exclude_pull_requests=true&per_page=100"
)
_IN_PROGRESS = f"{_RUNS}&status=in_progress"


class _EtagRequester:
    """Answer the branch endpoint like GitHub: 304 for the current ETag."""

    def __init__(self, env: _Env) -> None:
        self.env = env
        self.sent: list[tuple[str, str | None]] = []
        self.answers: list[int] = []
        self.usable = True

    def __call__(
        self,
        _verb: str,
        url: str,
        _parameters: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[dict[str, str], Any]:
        sent = (headers or {}).get("If-None-Match")
        self.sent.append((url, sent))
        etag = f'"{self.env.base_tip}"'
        if not self.usable:
            return {}, {"unexpected": True}
        if sent == etag:
            self.answers.append(304)
            return {"etag": etag}, None
        self.answers.append(200)
        return {"etag": etag}, {"commit": {"sha": self.env.base_tip}}


def _env() -> tuple[_Env, _EtagRequester]:
    env = _Env()
    env.manager.github_token = "t"
    requester = _EtagRequester(env)
    env.repo.requester.requestJsonAndCheck.side_effect = requester
    return env, requester


def _tip_run(
    env: _Env, branch: str = "main", bypass_prs: frozenset[int] = frozenset()
) -> str:
    """Load, fetch one base tip, save."""
    cache = env.load(bypass_prs)
    tip = cache.base_tip(branch)
    cache.save()
    return tip


def test_304_returns_the_stored_tip() -> None:
    env, requester = _env()
    _tip_run(env)
    stored = _read()["etags"][_MAIN]
    _age_snapshot()

    assert _tip_run(env) == "tip-main"

    assert requester.sent == [(_MAIN, None), (_MAIN, '"tip-main"')]
    assert requester.answers == [200, 304]
    assert _read()["etags"][_MAIN] == stored
    env.repo.get_branch.assert_not_called()


def test_200_replaces_the_stored_tip() -> None:
    env, requester = _env()
    _tip_run(env)
    _age_snapshot()
    env.base_tip = "tip-2"

    assert _tip_run(env) == "tip-2"

    assert requester.answers == [200, 200]
    entry = _read()["etags"][_MAIN]
    assert (entry["etag"], entry["data"]) == ('"tip-2"', "tip-2")


def test_unusable_answer_falls_back_to_get_branch() -> None:
    env, requester = _env()
    requester.usable = False

    assert _tip_run(env) == "tip-main"

    env.repo.get_branch.assert_called_once_with("main")
    assert not _read()["etags"]


@pytest.mark.parametrize("data", ["", 5, None])
def test_invalid_stored_tip_is_dropped(data: object) -> None:
    env, requester = _env()
    _tip_run(env)
    _age_snapshot()
    content = _read()
    content["etags"][_MAIN]["data"] = data
    _path().write_text(json.dumps(content), encoding="utf-8")

    assert _tip_run(env) == "tip-main"

    assert len(requester.sent) == 1
    env.repo.get_branch.assert_called_once_with("main")
    assert not _read()["etags"]


def test_one_entry_per_base_branch() -> None:
    env, requester = _env()
    cache = env.load()

    cache.base_tip("main")
    cache.base_tip("release/1 x")
    cache.save()

    urls = [_MAIN, f"{_BRANCHES}/release/1%20x"]
    assert [url for url, _ in requester.sent] == urls
    assert sorted(_read()["etags"]) == sorted(urls)


def test_section_survives_other_saves() -> None:
    env, _requester = _env()
    _tip_run(env)
    stored = _read()["etags"]

    # Save inside the 60 s window, without a base tip request.
    cache = env.load()
    cache.mergeable_state(cache.open_prs()[0])
    cache.save()
    assert _read()["etags"] == stored

    # New snapshot.
    _age_snapshot()
    cache = env.load()
    cache.open_prs()
    cache.save()
    assert _read()["etags"] == stored


def test_bypass_sends_no_header_and_stores() -> None:
    env, requester = _env()
    _tip_run(env)
    env.base_tip = "tip-2"

    assert _tip_run(env, bypass_prs=frozenset({5})) == "tip-2"

    assert requester.sent[-1] == (_MAIN, None)
    assert _read()["etags"][_MAIN]["data"] == "tip-2"


def test_cache_file_without_etags_loads() -> None:
    env, requester = _env()
    _tip_run(env)
    _age_snapshot()
    content = _read()
    del content["etags"]
    _path().write_text(json.dumps(content), encoding="utf-8")

    assert _tip_run(env) == "tip-main"

    assert requester.sent[-1] == (_MAIN, None)
    assert _MAIN in _read()["etags"]


class _RunsRequester:
    """Answer the two run listings like GitHub, each with its own ETag."""

    def __init__(self) -> None:
        # URL -> updated_at of its single run on sha5 / 5-x.
        self.updated = {_RUNS: "2026-10-27T09:00Z", _IN_PROGRESS: "2026-10-27T08:00Z"}
        self.sent: list[tuple[str, str | None]] = []
        self.answers: list[int] = []
        self.error: Exception | None = None

    def __call__(
        self,
        _verb: str,
        _url: str,
        parameters: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[dict[str, str], Any]:
        url = _IN_PROGRESS if "status" in (parameters or {}) else _RUNS
        if url == _IN_PROGRESS and self.error is not None:
            raise self.error
        sent = (headers or {}).get("If-None-Match")
        self.sent.append((url, sent))
        updated_at = self.updated[url]
        etag = f'"{url == _IN_PROGRESS}-{updated_at}"'
        if sent == etag:
            self.answers.append(304)
            return {"etag": etag}, None
        self.answers.append(200)
        run = {"head_sha": "sha5", "head_branch": "5-x", "updated_at": updated_at}
        return {"etag": etag}, {"workflow_runs": [run]}


def _runs_env() -> tuple[_Env, _RunsRequester]:
    env = _Env()
    env.manager.github_token = "t"
    requester = _RunsRequester()
    env.repo.requester.requestJsonAndCheck.side_effect = requester
    return env, requester


def _markers_run(env: _Env) -> dict[str, Any]:
    """Load, list the run markers through a branch-CI call, save."""
    cache = env.load()
    cache.branch_ci_status("5-x")
    cache.save()
    runs: dict[str, Any] = _read()["snapshot"]["runs"]
    return runs


def _markers(updated_at: str) -> dict[str, Any]:
    return {"by_sha": {"sha5": updated_at}, "by_branch": {"5-x": updated_at}}


def test_both_304_give_the_stored_markers() -> None:
    env, requester = _runs_env()
    first = _markers_run(env)
    stored = _read()["etags"]
    assert stored[_RUNS]["data"] == _markers("2026-10-27T09:00Z")
    assert stored[_IN_PROGRESS]["data"] == _markers("2026-10-27T08:00Z")
    _age_snapshot()

    assert _markers_run(env) == first == _markers("2026-10-27T09:00Z")

    assert requester.sent[2:] == [
        (_RUNS, stored[_RUNS]["etag"]),
        (_IN_PROGRESS, stored[_IN_PROGRESS]["etag"]),
    ]
    assert requester.answers == [200, 200, 304, 304]
    assert _read()["etags"] == stored


def test_304_and_200_are_merged() -> None:
    env, requester = _runs_env()
    _markers_run(env)
    _age_snapshot()
    requester.updated[_IN_PROGRESS] = "2026-10-27T10:00Z"

    assert _markers_run(env) == _markers("2026-10-27T10:00Z")

    assert requester.answers == [200, 200, 304, 200]
    entries = _read()["etags"]
    assert entries[_RUNS]["data"] == _markers("2026-10-27T09:00Z")
    assert entries[_IN_PROGRESS]["data"] == _markers("2026-10-27T10:00Z")


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {"by_sha": {}},
        {"by_sha": {}, "by_branch": []},
        {"by_sha": {"sha5": 5}, "by_branch": {}},
    ],
)
def test_broken_stored_markers_are_dropped(data: object) -> None:
    env, requester = _runs_env()
    _markers_run(env)
    _age_snapshot()
    content = _read()
    content["etags"][_RUNS]["data"] = data
    _path().write_text(json.dumps(content), encoding="utf-8")

    assert _markers_run(env) == _markers("2026-10-27T09:00Z")

    assert requester.sent[2] == (_RUNS, None)
    assert sorted(_read()["etags"]) == [_IN_PROGRESS]

    _age_snapshot()
    _markers_run(env)
    assert _read()["etags"][_RUNS]["data"] == _markers("2026-10-27T09:00Z")


def test_rate_limit_on_second_listing_saves_nothing() -> None:
    env, requester = _runs_env()
    _markers_run(env)
    _age_snapshot()
    before = _read()
    requester.updated[_RUNS] = "2026-10-27T11:00Z"
    requester.error = _rate_limit()
    cache = env.load()

    with pytest.raises(GitHubRateLimitError):
        cache.branch_ci_status("5-x")
    cache.save()

    assert _read() == before
