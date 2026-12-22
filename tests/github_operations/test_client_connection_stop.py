"""Tests for the connection stop attached by ``enable_connection_stop``."""

from pathlib import Path
from typing import Any

import pytest
import requests
from github import Github
from github.GithubException import GithubException
from github.Requester import Requester

from mcp_workspace.github_operations._client import (
    ConnectionSkipped,
    ConnectionStop,
    build_github_client,
    enable_connection_stop,
)

RAW = "_Requester__requestRaw"


class _FakeRaw:
    """Stand-in for ``Requester.__requestRaw``: raises queued errors, else 200."""

    def __init__(self, *errors: Exception) -> None:
        """Queue ``errors``; each call raises the next one until none are left."""
        self.errors = list(errors)
        self.calls = 0

    def __call__(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, Any], str]:
        """Count the request, then raise the next queued error or answer 200."""
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return 200, {}, "body"


@pytest.fixture
def log_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Turn the traffic log on, writing into ``tmp_path``."""
    monkeypatch.setattr("mcp_workspace.config.get_traffic_log_dir", lambda: tmp_path)
    return tmp_path


def _install(monkeypatch: pytest.MonkeyPatch, fake: _FakeRaw) -> None:
    """Replace the raw request of every requester with ``fake``."""
    monkeypatch.setattr(Requester, RAW, fake)


def _client() -> Github:
    """Build a client for github.com."""
    return build_github_client("tok", "https://api.github.com")


def _send(client: Github) -> Any:
    """Send one raw ``GET /x`` through ``client``'s requester."""
    return getattr(client.requester, RAW)(None, "GET", "/x", {}, None)


def test_without_stop_every_request_is_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a stop, a request after a connection failure is still sent."""
    fake = _FakeRaw(requests.exceptions.ConnectionError("down"))
    _install(monkeypatch, fake)
    client = _client()

    with pytest.raises(requests.exceptions.ConnectionError):
        _send(client)
    assert _send(client) == (200, {}, "body")

    assert fake.calls == 2


def test_connection_error_stops_later_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After a ``ConnectionError`` the next request is skipped, not sent."""
    fake = _FakeRaw(requests.exceptions.ConnectionError("down"))
    _install(monkeypatch, fake)
    client = _client()
    stop = enable_connection_stop(client)

    with pytest.raises(requests.exceptions.ConnectionError) as first:
        _send(client)
    assert not isinstance(first.value, ConnectionSkipped)
    with pytest.raises(ConnectionSkipped):
        _send(client)

    assert fake.calls == 1
    assert stop.failed is True


def test_timeout_stops_later_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    """After a ``Timeout`` the next request is skipped, not sent."""
    fake = _FakeRaw(requests.exceptions.Timeout("slow"))
    _install(monkeypatch, fake)
    client = _client()
    stop = enable_connection_stop(client)

    with pytest.raises(requests.exceptions.Timeout):
        _send(client)
    with pytest.raises(ConnectionSkipped):
        _send(client)

    assert fake.calls == 1
    assert stop.failed is True


@pytest.mark.parametrize(
    "error",
    [
        requests.exceptions.RetryError("retries exhausted"),
        GithubException(403, {"message": "forbidden"}, {}),
    ],
    ids=["retry_error", "http_403"],
)
def test_retry_error_and_http_error_do_not_stop(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """A ``RetryError`` or an HTTP error leaves the stop unset."""
    fake = _FakeRaw(error)
    _install(monkeypatch, fake)
    client = _client()
    stop = enable_connection_stop(client)

    with pytest.raises(type(error)):
        _send(client)
    assert stop.failed is False
    assert _send(client) == (200, {}, "body")

    assert fake.calls == 2


def test_shared_stop_across_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    """One stop on two clients: a failure on the first makes the second skip."""
    fake = _FakeRaw(requests.exceptions.ConnectionError("down"))
    _install(monkeypatch, fake)
    first, second = _client(), _client()
    stop = enable_connection_stop(first)
    assert enable_connection_stop(second, stop) is stop

    with pytest.raises(requests.exceptions.ConnectionError):
        _send(first)
    with pytest.raises(ConnectionSkipped):
        _send(second)

    assert fake.calls == 1


def test_given_stop_already_failed_skips_first_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stop that already failed makes a freshly attached client send nothing."""
    fake = _FakeRaw()
    _install(monkeypatch, fake)
    client = _client()
    enable_connection_stop(client, ConnectionStop(failed=True))

    with pytest.raises(ConnectionSkipped):
        _send(client)

    assert fake.calls == 0


def test_skip_writes_no_traffic_line(
    monkeypatch: pytest.MonkeyPatch, log_dir: Path
) -> None:
    """The skipped request writes no traffic-log line; the failed one writes one."""
    fake = _FakeRaw(requests.exceptions.ConnectionError("down"))
    _install(monkeypatch, fake)
    client = _client()
    enable_connection_stop(client)

    with pytest.raises(requests.exceptions.ConnectionError):
        _send(client)
    with pytest.raises(ConnectionSkipped):
        _send(client)

    files = list(log_dir.iterdir())
    assert len(files) == 1
    lines = files[0].read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert "ConnectionSkipped" not in lines[0]


def test_skipped_is_a_connection_error() -> None:
    """Existing network-error handlers catch a skip as a connection error."""
    assert isinstance(ConnectionSkipped(), requests.ConnectionError)
