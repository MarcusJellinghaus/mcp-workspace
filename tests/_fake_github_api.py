"""Fake GitHub HTTP layer: answers PyGithub's raw requests and records them.

Patches ``github.Requester.Requester._Requester__requestRaw`` on the class, so
every client built afterwards sends through the fake (the client's traffic-log
wrapper wraps the patched method). No request leaves the process.
"""

import json
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import pytest
from github.Requester import Requester

RAW = "_Requester__requestRaw"

Response = tuple[int, dict[str, Any], str]
# A body may be a callable receiving the decoded request body (GraphQL).
Body = Any


class FakeGitHubApi:
    """Answers PyGithub's raw requests from routes; records every request."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        """``(verb, full request URL)``, query string included, in send order."""
        self.routes: dict[tuple[str, str], tuple[int, Body] | Exception] = {}

    def route(self, verb: str, path: str, status: int, body: Body) -> None:
        """Answer ``verb path`` with ``status`` and ``body`` (JSON-encoded).

        Args:
            verb: HTTP verb, e.g. "GET".
            path: URL path without query, e.g. "/repos/owner/repo".
            status: HTTP status to answer with.
            body: JSON-serialisable body, or a callable that receives the
                decoded request body and returns one.
        """
        self.routes[(verb.upper(), path)] = (status, body)

    def fail(self, verb: str, path: str, exc: Exception) -> None:
        """Raise ``exc`` instead of answering ``verb path``.

        Args:
            verb: HTTP verb.
            path: URL path without query.
            exc: Exception raised from the raw request.
        """
        self.routes[(verb.upper(), path)] = exc

    def count(self, verb: str, path: str) -> int:
        """Return how many requests matched ``verb path`` (query ignored).

        Args:
            verb: HTTP verb.
            path: URL path without query.

        Returns:
            Number of recorded requests for that route.
        """
        return sum(
            1
            for v, url in self.calls
            if v == verb.upper() and urlsplit(url).path == path
        )

    def handle(self, verb: str, url: str, request_input: Any) -> Response:
        """Answer one raw request from the routes; unknown routes answer 404.

        Args:
            verb: HTTP verb.
            url: Absolute or relative request URL, query included.
            request_input: Encoded request body, or None.

        Returns:
            ``(status, headers, body text)`` as PyGithub's ``__requestRaw`` does.

        Raises:
            Exception: The exception registered with ``fail`` for this route.
        """
        self.calls.append((verb.upper(), url))
        answer = self.routes.get((verb.upper(), urlsplit(url).path))
        if answer is None:
            return 404, {}, json.dumps({"message": "Not Found"})
        if isinstance(answer, Exception):
            raise answer
        status, body = answer
        if callable(body):
            decoded = json.loads(request_input) if request_input else None
            body = body(decoded)
        return status, {"content-type": "application/json"}, json.dumps(body)

    def _raw(self) -> Callable[..., Response]:
        """Build the replacement for ``Requester.__requestRaw``."""
        api = self

        def fake(  # pylint: disable=too-many-arguments,too-many-positional-arguments
            _self: Requester,
            _cnx: Any,
            verb: str,
            url: str,
            _request_headers: Any,
            request_input: Any,
            stream: bool = False,  # pylint: disable=unused-argument
            follow_302_redirect: bool = False,  # pylint: disable=unused-argument
        ) -> Response:
            return api.handle(verb, url, request_input)

        return fake

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Patch ``github.Requester.Requester._Requester__requestRaw``.

        Args:
            monkeypatch: Undoes the patch at the end of the test.
        """
        monkeypatch.setattr(Requester, RAW, self._raw())

    def install_global(self) -> None:
        """Patch the requester for the whole process (scripts without pytest)."""
        setattr(Requester, RAW, self._raw())
