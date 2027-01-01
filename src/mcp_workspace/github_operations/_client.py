"""Centralized PyGithub client factory.

All PyGithub ``Github`` instances are created through ``build_github_client`` so
the timeout/retry policy lives in exactly one place and cannot drift across the
individual call sites.
"""

from __future__ import annotations

import contextlib
import logging
import time
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlsplit

from github import Auth, Github, GithubRetry
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import Timeout as RequestsTimeout

from mcp_workspace import config
from mcp_workspace.github_operations.rate_limit_status import record_rate_limit
from mcp_workspace.traffic_log import error_status, log_request, make_token_id

if TYPE_CHECKING:
    from types import TracebackType
    from typing import Self

    from urllib3 import BaseHTTPResponse
    from urllib3.connectionpool import ConnectionPool
    from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

GITHUB_REQUEST_TIMEOUT = 10
GITHUB_RETRY_TOTAL = 2
GITHUB_MAX_RATE_LIMIT_WAIT = 60

_warned_missing = False

# Set by a hop to another host (``cnx is not None``). PyGithub returns that
# hop's response from the enclosing API-host call too, so the API-host
# wrapper must not record those headers as the API host's budget.
_foreign_hop: ContextVar[bool] = ContextVar("_foreign_hop", default=False)


class ConnectionSkipped(RequestsConnectionError):
    """Raised instead of sending a request after an earlier connection failure.

    A ``requests`` ``ConnectionError``, so every existing handler treats a
    skipped request like any other network failure. Marked as traffic-logged
    up front: nothing is sent, so no hop writes a traffic line for it.
    """

    _traffic_logged = True


@dataclass
class ConnectionStop:
    """Opt-in per call: once ``failed``, the clients it is attached to send nothing.

    Set by a requests ``ConnectionError`` or ``Timeout`` on any attached
    client. ``RetryError``, HTTP errors and other exceptions leave it unset.
    """

    failed: bool = False


def enable_connection_stop(
    client: Github, stop: ConnectionStop | None = None
) -> ConnectionStop:
    """Attach ``stop`` (a new one when None) to ``client``; return it.

    Passing the same object to several clients makes them stop together.
    Clients without a stop send every request (mcp-coder reuses clients
    across calls, so the stop must not outlive the call that enabled it).

    Args:
        client: A client built by ``build_github_client``.
        stop: An existing stop to share, or None for a new one.

    Returns:
        The stop now attached to ``client``.
    """
    if stop is None:
        stop = ConnectionStop()
    # Any: the attribute is ad hoc, read by the traffic-log wrapper.
    requester: Any = client.requester
    requester._mcp_connection_stop = stop  # pylint: disable=protected-access
    return stop


class _LoggingGithubRetry(GithubRetry):
    """GithubRetry that logs long sleeps and writes traffic-log retry lines.

    Any sleep longer than 15s is logged on our own logger. When the traffic
    log is on, each retried attempt writes one ``retry ...`` line.
    """

    def __init__(
        self,
        *,
        api_host: str | None = None,
        token_id: str = "-",  # noqa: S107  # sha256 prefix, not a secret
        **kwargs: Any,
    ) -> None:
        """Remember the API host (to redact foreign-host queries) and the token ID."""
        self.api_host = api_host
        self.token_id = token_id
        super().__init__(**kwargs)

    def new(self, **kw: Any) -> Self:
        """Carry ``api_host`` and ``token_id`` into the copy urllib3 makes on every ``increment``.

        Returns:
            The new retry object, with ``api_host`` and ``token_id`` preserved.
        """
        kw["api_host"] = self.api_host
        kw["token_id"] = self.token_id
        return super().new(**kw)

    def increment(  # type: ignore[override]  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        method: str | None = None,
        url: str | None = None,
        response: BaseHTTPResponse | None = None,
        error: Exception | None = None,
        _pool: ConnectionPool | None = None,
        _stacktrace: TracebackType | None = None,
    ) -> Retry:
        """Record the rate-limit budget, then write a ``retry`` traffic line.

        The budget is recorded before ``super().increment``, which raises
        ``RateLimitExceededExceedsMaxWait`` for waits over
        ``max_rate_limit_wait`` — the response that says why must still be
        recorded. Only responses from the API host are recorded.

        If ``super().increment`` raises, no traffic line is written: the
        exception leaves ``__requestRaw`` and the traffic-log wrapper writes
        ``ERR``.

        Returns:
            The retry object from ``super().increment``.
        """
        if self.api_host is not None and (_pool is None or _pool.host == self.api_host):
            record_rate_limit(self.api_host, getattr(response, "headers", None))
        new_retry = super().increment(
            method,
            url,
            response,  # type: ignore[arg-type]
            error,
            _pool,
            _stacktrace,
        )
        if response is not None:
            status, headers = f"retry {response.status}", response.headers
        else:
            status, headers = f"retry {type(error).__name__}", None
        logged_url = url or "-"
        # urllib3 passes path + query only; a pool for another host (the 302
        # hop to a signed blob URL) carries a SAS signature in the query.
        if (
            _pool is not None
            and self.api_host is not None
            and _pool.host != self.api_host
        ):
            logged_url = logged_url.split("?", 1)[0]
        log_request(
            method or "-", logged_url, status, headers, None, token_id=self.token_id
        )
        return new_retry

    def sleep(self, response: BaseHTTPResponse | None = None) -> None:
        """Log the upcoming wait if it exceeds 15s, then sleep as urllib3 would.

        Computes the wait the same way ``Retry.sleep`` does: a truthy
        ``Retry-After`` wins, otherwise the backoff that
        ``GithubRetry.increment`` patched onto this instance.
        """
        retry_after = (
            self.get_retry_after(response)
            if self.respect_retry_after_header and response
            else None
        )
        wait = retry_after or self.get_backoff_time()
        if wait > 15:
            headers = response.headers if response is not None else {}
            seconds = round(wait)
            if "Retry-After" in headers:
                msg = (
                    f"GitHub requested a retry after {seconds}s "
                    "(Retry-After header), waiting"
                )
            elif headers.get("X-RateLimit-Remaining") == "0":
                msg = (
                    "GitHub REST rate limit exhausted for this token, "
                    f"waiting {seconds}s for the quota to reset"
                )
                reset = headers.get("X-RateLimit-Reset", "")
                if reset.isdigit():
                    reset_at = datetime.fromtimestamp(int(reset), UTC)
                    msg += f" (resets {reset_at.strftime('%H:%M:%S')} UTC)"
            else:
                msg = (
                    f"GitHub secondary rate limit hit, waiting {seconds}s "
                    "before retrying"
                )
            if self.history:
                last = self.history[-1]
                msg += f" ({last.method} {last.url})"
            logger.info(msg)
        super().sleep(response)


def check_token_destination(base_url: str) -> None:
    """Refuse an API base URL whose host may not receive the token.

    Allowed: ``api.github.com``, ``api.<tenant>.ghe.com``, and hosts listed
    in ``[github] enterprise_hosts``. The host comes from the git remote, so
    without this check the token goes wherever ``origin`` points.

    Raises:
        ValueError: If the host is not allowed.
    """
    host = (urlsplit(base_url).hostname or "").lower()
    if host == "api.github.com":
        return
    if host.startswith("api.") and host.endswith(".ghe.com"):
        return
    if host in config.get_enterprise_hosts():
        return
    raise ValueError(
        f"Refusing to send the GitHub token to '{host}'. For a GitHub "
        "Enterprise Server, add the host to [github] enterprise_hosts "
        "in config.toml."
    )


def build_github_client(token: str, base_url: str) -> Github:
    """Create a PyGithub client with bounded timeout/retry.

    timeout=10 with total=2 gives ~30s worst case on an unreachable host
    (1 initial + 2 retries). total=2 also caps 403 secondary-rate-limit
    retries to 2 attempts — deliberate, do NOT raise back. Rate-limit waits
    are not capped by the timeout but by ``max_rate_limit_wait=60``: a
    primary-limit wait longer than 60s (until the quota resets, up to 1h)
    raises ``RateLimitExceededExceedsMaxWait`` immediately instead of
    waiting. The cap must stay >= ``secondary_rate_wait`` (60s) so a
    secondary limit still waits. ``_LoggingGithubRetry`` logs long waits.
    Every client records the rate-limit budget of its API host's responses
    (``rate_limit_status``); when the traffic log is on, every HTTP hop also
    writes one traffic line. ``check_token_destination`` runs first, so a
    host that may not receive the token raises ``ValueError`` before any
    client exists.

    Args:
        token: GitHub personal access token.
        base_url: API base URL (e.g. ``https://api.github.com`` or a GHE host).

    Returns:
        A configured ``github.Github`` instance.
    """
    check_token_destination(base_url)
    api_host = urlsplit(base_url).hostname
    auth = Auth.Token(token)
    tid = make_token_id(token)
    client = Github(
        auth=auth,
        base_url=base_url,
        timeout=GITHUB_REQUEST_TIMEOUT,
        retry=_LoggingGithubRetry(
            total=GITHUB_RETRY_TOTAL,
            max_rate_limit_wait=GITHUB_MAX_RATE_LIMIT_WAIT,
            api_host=api_host,
            token_id=tid,
        ),
    )
    _install_traffic_log(client, api_host, tid)
    return client


def _install_traffic_log(
    client: Github,
    api_host: str | None,
    token_id: str = "-",  # noqa: S107  # sha256 prefix, not a secret
) -> None:
    """Wrap this client's ``Requester.__requestRaw`` to record and log each HTTP hop.

    Always installed. Each response from ``api_host`` (``cnx is None``),
    successful or raised, updates the rate-limit budget; a hop to another
    host does not, nor does the API-host call that returns that hop's
    response. Traffic lines are written only when the traffic log is
    on (``log_request`` returns early otherwise).

    The wrapper is an instance attribute, so PyGithub's own recursive
    ``self.__requestRaw(...)`` calls for 202/301/302 hops pass it again.

    It also enforces a ``ConnectionStop`` attached by
    ``enable_connection_stop``, read at call time: a connection failure sets
    it, and once set every request raises ``ConnectionSkipped`` unsent,
    writing no traffic line.
    """
    global _warned_missing  # noqa: PLW0603  # module-level state, reset by tests
    # Any: this function patches a private, name-mangled PyGithub attribute.
    requester: Any = client.requester
    original = getattr(requester, "_Requester__requestRaw", None)
    if original is None:
        if not _warned_missing:
            _warned_missing = True
            logger.warning(
                "rate-limit budget and traffic log disabled: PyGithub internals changed"
            )
        return

    def wrapper(
        cnx: Any, verb: str, url: str, *args: Any, **kwargs: Any
    ) -> tuple[int, dict[str, Any], Any]:
        # PyGithub passes a non-None cnx only for a host other than base_url
        # (__customConnection, e.g. the 302 hop to a signed blob URL); drop
        # that hop's query (SAS signature).
        logged_url = url.split("?", 1)[0] if cnx is not None else url
        stop: ConnectionStop | None = getattr(requester, "_mcp_connection_stop", None)
        if stop is not None and stop.failed:
            # Nothing is sent, so no traffic line; the class-level marker keeps
            # an enclosing hop's wrapper from writing one either.
            logger.debug("skipped %s %s after a connection failure", verb, logged_url)
            raise ConnectionSkipped(f"skipped {verb} after a connection failure")
        # An API-host hop starts unflagged and restores the outer flag when
        # done; a foreign hop flags itself for the API-host hop around it.
        hop_token = _foreign_hop.set(False) if cnx is None else None
        if cnx is not None:
            _foreign_hop.set(True)
        start = time.monotonic()
        try:
            status, headers, output = original(cnx, verb, url, *args, **kwargs)
        except Exception as exc:
            if stop is not None and isinstance(
                exc, (RequestsConnectionError, RequestsTimeout)
            ):
                stop.failed = True
            if not getattr(exc, "_traffic_logged", False):
                # The hop that raised handles it; enclosing hops only re-raise.
                if cnx is None:
                    record_rate_limit(api_host, getattr(exc, "headers", None))
                log_request(
                    verb,
                    logged_url,
                    error_status(exc),
                    getattr(exc, "headers", None),
                    start,
                    token_id=token_id,
                )
                with contextlib.suppress(Exception):
                    # Any: the marker is ad hoc, on an arbitrary exception type.
                    cast(Any, exc)._traffic_logged = True
            raise
        finally:
            foreign = _foreign_hop.get()
            if hop_token is not None:
                _foreign_hop.reset(hop_token)
        if cnx is None and not foreign:
            record_rate_limit(api_host, headers)
        log_request(
            verb,
            logged_url,
            str(status),
            headers,
            start,
            token_id=token_id,
            body=output,
        )
        return status, headers, output

    requester._Requester__requestRaw = wrapper
