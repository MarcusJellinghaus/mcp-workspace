"""Tests for the rate-limit recording hooks installed by ``build_github_client``."""

import io
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock

import pytest
import urllib3
from github.GithubException import GithubException, RateLimitExceededExceedsMaxWait
from github.Requester import Requester

from mcp_workspace.github_operations._client import (
    _LoggingGithubRetry,
    build_github_client,
)
from mcp_workspace.github_operations.rate_limit_status import (
    RateLimitStatus,
    get_rate_limit_status,
)

RAW = "_Requester__requestRaw"
RESET = 1_900_000_000

Response = tuple[int, dict[str, Any], str]
Handler = Callable[[Requester, Any, str, str, bool], Response]


def _rate(
    resource: str,
    remaining: int = 4211,
    limit: int = 5000,
    used: int = 789,
    reset: int = RESET,
) -> dict[str, str]:
    """Build lower-case rate-limit headers as PyGithub hands them to the wrapper."""
    return {
        "x-ratelimit-resource": resource,
        "x-ratelimit-limit": str(limit),
        "x-ratelimit-remaining": str(remaining),
        "x-ratelimit-used": str(used),
        "x-ratelimit-reset": str(reset),
    }


def _fake_raw(monkeypatch: pytest.MonkeyPatch, handler: Handler) -> None:
    """Replace ``Requester.__requestRaw`` with ``handler`` (no network)."""

    def fake(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self: Requester,
        cnx: Any,
        verb: str,
        url: str,
        requestHeaders: Any,  # pylint: disable=unused-argument
        input: Any,  # pylint: disable=redefined-builtin,unused-argument
        stream: bool = False,  # pylint: disable=unused-argument
        follow_302_redirect: bool = False,
    ) -> Response:
        return handler(self, cnx, verb, url, follow_302_redirect)

    monkeypatch.setattr(Requester, RAW, fake)


def _raw(client: Any, url: str = "/x", **kwargs: Any) -> Any:
    """Send one raw API-host request through the client's requester."""
    return getattr(client.requester, RAW)(None, "GET", url, {}, None, **kwargs)


def _client() -> Any:
    """Build a client for ``api.github.com``."""
    return build_github_client("tok", "https://api.github.com")


def test_success_records_core(monkeypatch: pytest.MonkeyPatch) -> None:
    """A REST response records ``core`` for ``api.github.com`` with all fields."""
    _fake_raw(monkeypatch, lambda *_: (200, _rate("core"), "{}"))

    _raw(_client())

    status = get_rate_limit_status()["core"]
    assert isinstance(status, RateLimitStatus)
    assert (status.limit, status.remaining, status.used) == (5000, 4211, 789)
    assert status.reset_at == datetime.fromtimestamp(RESET, UTC)
    assert status.observed_at.tzinfo is not None


def test_graphql_and_search_record_own_resource(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GraphQL and search pass the wrapper and record their resource; core stays."""

    def handler(
        _self: Requester, _cnx: Any, verb: str, url: str, _follow: bool
    ) -> Response:
        if verb == "POST" and url.endswith("/graphql"):
            return 200, _rate("graphql", remaining=4990), '{"data": {}}'
        if "/search/issues" in url:
            return (
                200,
                _rate("search", remaining=29, limit=30, used=1),
                '{"total_count": 0, "incomplete_results": false, "items": []}',
            )
        return 200, _rate("core"), "{}"

    _fake_raw(monkeypatch, handler)
    client = _client()
    _raw(client)
    core_before = get_rate_limit_status()["core"]

    client.requester.graphql_query("query { viewer { login } }", {})
    list(client.search_issues("is:issue"))

    status = get_rate_limit_status()
    assert status["graphql"].remaining == 4990
    assert status["search"].remaining == 29
    assert status["core"] == core_before


def test_response_without_resource_records_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A response without ``x-ratelimit-resource`` leaves the record empty."""
    headers = _rate("core")
    del headers["x-ratelimit-resource"]
    _fake_raw(monkeypatch, lambda *_: (200, headers, "{}"))

    _raw(_client())

    assert not get_rate_limit_status()


@pytest.mark.parametrize("exc_type", [GithubException, RateLimitExceededExceedsMaxWait])
def test_exception_records_and_propagates(
    monkeypatch: pytest.MonkeyPatch, exc_type: type[GithubException]
) -> None:
    """Headers of a raised GitHub exception are recorded; the exception propagates."""

    def handler(*_: Any) -> Response:
        raise exc_type(403, {"message": "x"}, _rate("core", remaining=0))

    _fake_raw(monkeypatch, handler)

    with pytest.raises(exc_type):
        _raw(_client())

    assert get_rate_limit_status()["core"].remaining == 0


def test_blob_hop_records_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 302 hop to another host (``cnx`` set) does not record its headers."""

    def handler(
        self: Requester, cnx: Any, verb: str, url: str, follow: bool
    ) -> Response:
        if cnx is None and follow:
            result: Response = getattr(self, RAW)(
                object(), verb, "/blob?sig=secret", {}, None, follow_302_redirect=True
            )
            return result
        return 200, _rate("blob"), ""

    _fake_raw(monkeypatch, handler)

    _raw(_client(), "/x?archive=zip", follow_302_redirect=True)

    assert not get_rate_limit_status()


@pytest.mark.usefixtures("allow_test_ghes_hosts")
def test_ghe_records_under_its_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """A GHE client records under its own host, not ``api.github.com``."""
    _fake_raw(monkeypatch, lambda *_: (200, _rate("core"), "{}"))

    _raw(build_github_client("tok", "https://ghe.example.com/api/v3"))

    assert get_rate_limit_status("ghe.example.com")["core"].remaining == 4211
    assert not get_rate_limit_status()


def test_malformed_headers_return_normally(monkeypatch: pytest.MonkeyPatch) -> None:
    """Malformed values are ignored; the request still returns its response."""
    headers = {**_rate("core"), "x-ratelimit-remaining": "abc"}
    _fake_raw(monkeypatch, lambda *_: (200, headers, "body"))

    assert _raw(_client()) == (200, headers, "body")
    assert not get_rate_limit_status()


# --- ``increment`` -----------------------------------------------------------


def _stub(status: int, headers: dict[str, str], message: str = "") -> Any:
    """Build a urllib3 response stub with a JSON message body."""
    body = io.BytesIO(json.dumps({"message": message}).encode())
    return urllib3.HTTPResponse(
        body=body, headers=headers, status=status, preload_content=False
    )


def _secondary_403() -> Any:
    """A retry-able 403 carrying rate-limit headers and ``Retry-After: 1``."""
    return _stub(403, {**_rate("core", remaining=100), "Retry-After": "1"})


def test_increment_records() -> None:
    """``increment`` records the response headers for the API host."""
    _LoggingGithubRetry(total=2, api_host="api.github.com").increment(
        "GET", "/x", response=_secondary_403()
    )

    assert get_rate_limit_status()["core"].remaining == 100


def test_increment_foreign_pool_records_nothing() -> None:
    """A retry on a pool for another host records nothing."""
    _LoggingGithubRetry(total=2, api_host="api.github.com").increment(
        "GET",
        "/blob",
        response=_secondary_403(),
        _pool=Mock(host="blob.example.net"),
    )

    assert not get_rate_limit_status()


def test_increment_without_api_host_records_nothing() -> None:
    """Without ``api_host`` there is no host to record under."""
    _LoggingGithubRetry(total=2).increment("GET", "/x", response=_secondary_403())

    assert not get_rate_limit_status()


def test_increment_over_cap_raises_and_records() -> None:
    """A primary limit over the wait cap raises, and the budget is still recorded."""
    reset = int(time.time()) + 600
    # urllib3's header dict is case-insensitive: GithubRetry finds X-RateLimit-Reset.
    headers = _rate("core", remaining=0, used=5000, reset=reset)
    retry = _LoggingGithubRetry(
        total=2, max_rate_limit_wait=60, api_host="api.github.com"
    )

    with pytest.raises(RateLimitExceededExceedsMaxWait):
        retry.increment(
            "GET",
            "/x",
            response=_stub(403, headers, "API rate limit exceeded for user ID 1."),
        )

    status = get_rate_limit_status()["core"]
    assert status.remaining == 0
    assert status.reset_at == datetime.fromtimestamp(reset, UTC)
