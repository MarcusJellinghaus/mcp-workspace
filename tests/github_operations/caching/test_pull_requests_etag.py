"""Tests for PullRequestCache's conditional requests (``etags`` section)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from ._pr_cache_test_helpers import _age_snapshot, _Env, _path, _read

_BRANCHES = "https://api.github.com/repos/o/r/branches"
_MAIN = f"{_BRANCHES}/main"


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
