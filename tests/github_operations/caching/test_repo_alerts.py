"""Tests for the repo-level security alerts cache (get_repo_alerts)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.caching._store import cache_file_path
from mcp_workspace.github_operations.caching.errors import GitHubRateLimitError
from mcp_workspace.github_operations.caching.repo_alerts import (
    REPO_ALERTS_CACHE_VERSION,
    get_repo_alerts,
)
from mcp_workspace.utils.repo_identifier import RepoIdentifier
from mcp_workspace.utils.timezone_utils import format_for_cache, utc_now

_REPO_ID = RepoIdentifier("o", "r")
_URL = "https://api.github.com/repos/o/r"
_DEPENDABOT = f"{_URL}/dependabot/alerts"
_SECRET = f"{_URL}/secret-scanning/alerts"
_CODE = f"{_URL}/code-scanning/alerts"
_KINDS = ("dependabot", "secret_scanning", "code_scanning")
_KIND_URLS = {
    "dependabot": _DEPENDABOT,
    "secret_scanning": _SECRET,
    "code_scanning": _CODE,
}


def _dependabot_alert(n: int, severity: Any = "high") -> dict[str, Any]:
    return {
        "number": n,
        "html_url": f"https://github.com/o/r/security/dependabot/{n}",
        "security_advisory": {"severity": severity, "summary": f"Advisory {n}"},
    }


_SECRET_ALERT: dict[str, Any] = {
    "number": 7,
    "html_url": "https://github.com/o/r/security/secret-scanning/7",
    "secret_type_display_name": "GitHub Personal Access Token",
    "secret": "s3cr3t",
}


def _code_alert(security: str | None, severity: str = "warning") -> dict[str, Any]:
    return {
        "number": 3,
        "html_url": "https://github.com/o/r/security/code-scanning/3",
        "rule": {
            "security_severity_level": security,
            "severity": severity,
            "description": "SQL injection",
        },
    }


def _ok(data: list[dict[str, Any]], headers: dict[str, str] | None = None) -> Any:
    return (headers or {}, data)


def _rate_limit() -> GithubException:
    return GithubException(
        403,
        {"message": "API rate limit exceeded"},
        {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1900000000"},
    )


def _manager(responses: dict[str, Any] | None = None) -> Mock:
    """Manager whose repo answers each alerts URL from ``responses``.

    A response is a ``(headers, data)`` tuple or an exception to raise.
    Missing URLs answer an empty page.
    """
    table = responses or {}

    def request(method: str, url: str, parameters: Any = None) -> Any:
        assert method == "GET"
        response = table.get(url, ({}, []))
        if isinstance(response, BaseException):
            raise response
        return response

    repo = Mock()
    repo.url = _URL
    repo.default_branch = "main"
    repo.requester.requestJsonAndCheck.side_effect = request
    manager = Mock()
    manager.repo_identifier = _REPO_ID
    manager._get_repository.return_value = repo
    return manager


def _requester(manager: Mock) -> Mock:
    requester: Mock = manager._get_repository.return_value.requester
    return requester


def _params(manager: Mock, url: str) -> dict[str, Any]:
    for call in _requester(manager).requestJsonAndCheck.call_args_list:
        if call.args[1] == url:
            params: dict[str, Any] = call.kwargs["parameters"]
            return params
    raise AssertionError(f"no request to {url}")


def _path() -> Path:
    return cache_file_path(_REPO_ID, "alerts")


def _read() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(_path().read_text(encoding="utf-8"))
    return data


def _kind(count: int = 0) -> dict[str, Any]:
    return {
        "count": count,
        "truncated": False,
        "items": [],
        "unavailable": None,
        "severity_counts": {},
    }


def _write_entry(
    expired: bool = False,
    alerts: Any = None,
    version: int = REPO_ALERTS_CACHE_VERSION,
) -> Path:
    offset = timedelta(minutes=-1) if expired else timedelta(minutes=5)
    stored = alerts
    if stored is None:
        stored = {
            "dependabot": _kind(9),
            "secret_scanning": _kind(),
            "code_scanning": _kind(),
            "fetched_at": "2026-01-01T00:00:00+00:00",
        }
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "version": version,
                "expires_at": format_for_cache(utc_now() + offset),
                "alerts": stored,
            }
        ),
        encoding="utf-8",
    )
    return path


class TestKinds:
    """Each kind maps the whitelisted fields of its payload."""

    def test_dependabot_two_alerts(self) -> None:
        manager = _manager(
            {_DEPENDABOT: _ok([_dependabot_alert(1), _dependabot_alert(2, "low")])}
        )
        result = get_repo_alerts(manager)

        kind = result["dependabot"]
        assert kind["count"] == 2
        assert kind["truncated"] is False
        assert kind["unavailable"] is None
        assert kind["items"] == [
            {
                "severity": "high",
                "title": "Advisory 1",
                "url": "https://github.com/o/r/security/dependabot/1",
            },
            {
                "severity": "low",
                "title": "Advisory 2",
                "url": "https://github.com/o/r/security/dependabot/2",
            },
        ]
        params = _params(manager, _DEPENDABOT)
        assert params["state"] == "open"
        assert params["per_page"] == 100

    def test_dependabot_truncated_page(self) -> None:
        alerts = [_dependabot_alert(n) for n in range(100)]
        link = f'<{_DEPENDABOT}?page=2>; rel="next", <{_DEPENDABOT}?page=3>; rel="last"'
        manager = _manager({_DEPENDABOT: _ok(alerts, {"link": link})})

        kind = get_repo_alerts(manager)["dependabot"]

        assert kind["count"] == 100
        assert kind["truncated"] is True
        assert len(kind["items"]) == 5

    def test_severity_counts_cover_whole_page(self) -> None:
        alerts = [
            _dependabot_alert(n, "high" if n == 6 else "low") for n in range(1, 9)
        ]
        manager = _manager({_DEPENDABOT: _ok(alerts)})

        result = get_repo_alerts(manager)

        kind = result["dependabot"]
        assert len(kind["items"]) == 5
        assert kind["severity_counts"] == {"low": 7, "high": 1}
        assert type(kind["severity_counts"]) is dict
        assert _read()["alerts"] == result

    def test_missing_or_invalid_severity_not_counted(self) -> None:
        alerts = [
            _dependabot_alert(1, None),
            _dependabot_alert(2, ""),
            _dependabot_alert(3, 3),
            {"number": 4},
        ]
        manager = _manager({_DEPENDABOT: _ok(alerts)})

        kind = get_repo_alerts(manager)["dependabot"]

        assert kind["count"] == 4
        assert kind["severity_counts"] == {}

    def test_secret_scanning_never_keeps_secret(self) -> None:
        manager = _manager({_SECRET: _ok([_SECRET_ALERT])})
        result = get_repo_alerts(manager)

        assert result["secret_scanning"]["items"] == [
            {
                "severity": None,
                "title": "GitHub Personal Access Token",
                "url": "https://github.com/o/r/security/secret-scanning/7",
            }
        ]
        assert result["secret_scanning"]["severity_counts"] == {}
        assert "s3cr3t" not in json.dumps(result)
        assert "s3cr3t" not in _path().read_text(encoding="utf-8")
        params = _params(manager, _SECRET)
        assert params["hide_secret"] == "true"
        assert params["state"] == "open"

    @pytest.mark.parametrize(
        ("security", "severity", "expected"),
        [
            ("critical", "warning", "critical"),
            (None, "warning", "warning"),
            (None, "none", "none"),
        ],
    )
    def test_code_scanning_severity(
        self, security: str | None, severity: str, expected: str
    ) -> None:
        manager = _manager({_CODE: _ok([_code_alert(security, severity)])})
        kind = get_repo_alerts(manager)["code_scanning"]

        assert kind["items"] == [
            {
                "severity": expected,
                "title": "SQL injection",
                "url": "https://github.com/o/r/security/code-scanning/3",
            }
        ]
        assert kind["severity_counts"] == {expected: 1}
        params = _params(manager, _CODE)
        assert params["ref"] == "main"
        assert params["state"] == "open"

    def test_missing_fields_become_empty_strings(self) -> None:
        manager = _manager({_DEPENDABOT: _ok([{"number": 1}])})
        kind = get_repo_alerts(manager)["dependabot"]
        assert kind["items"] == [{"severity": None, "title": "", "url": ""}]

    def test_fetched_at_is_iso(self) -> None:
        result = get_repo_alerts(_manager())
        assert isinstance(datetime.fromisoformat(result["fetched_at"]), datetime)


@pytest.mark.parametrize("status", [403, 404])
@pytest.mark.parametrize("kind", _KINDS)
def test_forbidden_or_missing_kind_is_unavailable(kind: str, status: int) -> None:
    error = GithubException(status, {"message": "Resource not accessible"}, {})
    responses: dict[str, Any] = {
        _DEPENDABOT: _ok([_dependabot_alert(1)]),
        _SECRET: _ok([_SECRET_ALERT]),
        _CODE: _ok([_code_alert("high")]),
    }
    responses[_KIND_URLS[kind]] = error

    result = get_repo_alerts(_manager(responses))

    assert result[kind] == {  # type: ignore[literal-required]
        "count": 0,
        "truncated": False,
        "items": [],
        "unavailable": f"{status}: Resource not accessible",
        "severity_counts": {},
    }
    for other in _KINDS:
        if other != kind:
            assert result[other]["count"] == 1  # type: ignore[literal-required]
            assert result[other]["unavailable"] is None  # type: ignore[literal-required]
    assert _read()["alerts"] == result


class TestErrors:
    """Rate limits and other errors propagate and store nothing."""

    def test_rate_limit_raises_and_keeps_entry(self) -> None:
        path = _write_entry(expired=True)
        before = path.read_text(encoding="utf-8")
        manager = _manager({_SECRET: _rate_limit()})

        with pytest.raises(GitHubRateLimitError):
            get_repo_alerts(manager)
        assert path.read_text(encoding="utf-8") == before

    @pytest.mark.parametrize("force", [False, True])
    def test_get_repository_rate_limit(self, force: bool) -> None:
        if not force:
            _write_entry(expired=True)
        before = _path().read_text(encoding="utf-8") if _path().exists() else None
        manager = _manager()
        manager._get_repository.side_effect = _rate_limit()

        with pytest.raises(GitHubRateLimitError):
            get_repo_alerts(manager, force=force)
        after = _path().read_text(encoding="utf-8") if _path().exists() else None
        assert after == before

    def test_server_error_propagates(self) -> None:
        manager = _manager({_CODE: GithubException(500, {"message": "boom"}, {})})

        with pytest.raises(GithubException) as exc_info:
            get_repo_alerts(manager)
        assert not isinstance(exc_info.value, GitHubRateLimitError)
        assert exc_info.value.status == 500
        assert not _path().exists()

    def test_repository_not_accessible(self) -> None:
        manager = _manager()
        manager._get_repository.return_value = None

        result = get_repo_alerts(manager)

        for kind in _KINDS:
            assert result[kind]["unavailable"] == "repository not accessible"  # type: ignore[literal-required]
            assert result[kind]["count"] == 0  # type: ignore[literal-required]
            assert result[kind]["severity_counts"] == {}  # type: ignore[literal-required]
        assert isinstance(result["fetched_at"], str)
        assert not _path().exists()


class TestCache:
    """The entry is reused until it expires or ``force`` is set."""

    def test_second_call_within_expiry_makes_no_request(self) -> None:
        manager = _manager({_DEPENDABOT: _ok([_dependabot_alert(1)])})
        first = get_repo_alerts(manager)
        calls = _requester(manager).requestJsonAndCheck.call_count

        second = get_repo_alerts(manager)

        assert second == first
        assert _requester(manager).requestJsonAndCheck.call_count == calls
        assert _read()["version"] == REPO_ALERTS_CACHE_VERSION
        assert isinstance(_read()["expires_at"], str)

    def test_valid_entry_used(self) -> None:
        _write_entry()
        manager = _manager()

        result = get_repo_alerts(manager)

        assert result["dependabot"]["count"] == 9
        manager._get_repository.assert_not_called()

    def test_expired_entry_fetched_again(self) -> None:
        _write_entry(expired=True)
        manager = _manager({_DEPENDABOT: _ok([_dependabot_alert(1)])})

        result = get_repo_alerts(manager)

        assert result["dependabot"]["count"] == 1
        assert _read()["alerts"]["dependabot"]["count"] == 1

    def test_version_1_entry_fetched_again(self) -> None:
        _write_entry(version=1)
        manager = _manager({_DEPENDABOT: _ok([_dependabot_alert(1)])})

        result = get_repo_alerts(manager)

        assert result["dependabot"]["count"] == 1
        manager._get_repository.assert_called_once_with()
        assert _read()["version"] == REPO_ALERTS_CACHE_VERSION

    def test_force_fetches_and_replaces(self) -> None:
        _write_entry()
        manager = _manager({_DEPENDABOT: _ok([_dependabot_alert(1)])})

        result = get_repo_alerts(manager, force=True)

        assert result["dependabot"]["count"] == 1
        assert _read()["alerts"] == result

    @pytest.mark.parametrize(
        "alerts",
        [
            {
                "dependabot": _kind(9),
                "secret_scanning": _kind(),
                "fetched_at": "2026-01-01T00:00:00+00:00",
            },
            {
                "dependabot": _kind(9),
                "secret_scanning": _kind(),
                "code_scanning": _kind(),
            },
            {
                "dependabot": [],
                "secret_scanning": _kind(),
                "code_scanning": _kind(),
                "fetched_at": "2026-01-01T00:00:00+00:00",
            },
            "not a dict",
        ],
        ids=["missing-kind", "missing-fetched-at", "kind-not-dict", "not-dict"],
    )
    def test_malformed_entry_fetched_again(self, alerts: Any) -> None:
        _write_entry(alerts=alerts)
        manager = _manager({_DEPENDABOT: _ok([_dependabot_alert(1)])})

        result = get_repo_alerts(manager)

        assert result["dependabot"]["count"] == 1
        manager._get_repository.assert_called_once_with()
