"""Opt-in GitHub traffic log: one line per HTTP request with the caller chain.

Stdlib only (plus ``mcp_workspace.config`` and the stdlib-only
``mcp_workspace.utils.file_lock``): ``main.py`` imports this module and must not
load PyGithub or ``requests``. Never writes tokens, auth headers or
request/response bodies; of a response body, only its size is written.

The file lock sits on the shared high-offset byte of ``file_lock``. An older
install locked byte 0, so an old and a new install writing the same log don't
exclude each other; accepted because the log is opt-in.
"""

import hashlib
import logging
import os
import socket
import sys
import threading
import time
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from types import FrameType
from typing import Any
from urllib.parse import urlsplit

from mcp_workspace import config
from mcp_workspace.utils.file_lock import try_lock_fd, unlock_fd

logger = logging.getLogger(__name__)

_command = ""
_thread_lock = threading.Lock()
_warned_skip = False

_HOST = socket.gethostname() or "-"

_LOCK_TRIES = 50
_LOCK_WAIT_SECONDS = 0.002

_PACKAGES = frozenset({"mcp_coder", "mcp_workspace"})
_SKIP_MODULES = frozenset(
    {"mcp_workspace.traffic_log", "mcp_workspace.github_operations._client"}
)
_DROP = ("<locals>.wrapper", "<listcomp>", "<genexpr>", "<lambda>", "<module>")


def set_traffic_log_context(command: str) -> None:
    """Register the command name written on every line (set once at startup).

    Args:
        command: Command name, e.g. ``"mcp-workspace server"``.
    """
    global _command  # noqa: PLW0603  # module-level state, reset by tests
    _command = command


def make_token_id(token: str | None) -> str:
    """Return the token ID written on traffic lines: an 8-hex sha256 prefix.

    The same sha256 as ``base_manager._token_key``. It identifies a token, not
    an account, and never reveals the token itself.

    Args:
        token: The GitHub token, or None.

    Returns:
        The first 8 hex characters of ``sha256(token)``, or ``-`` without a token.
    """
    if not token:
        return "-"
    return hashlib.sha256(token.encode()).hexdigest()[:8]


def log_request(  # pylint: disable=too-many-arguments
    method: str,
    url: str,
    status: str,
    headers: Mapping[str, Any] | None,
    started: float | None,
    *,
    token_id: str = "-",  # noqa: S107  # sha256 prefix, not a secret
    body: object = None,
) -> None:
    """Append one traffic line when the log is on. Never raises.

    ``started`` is the caller's ``time.monotonic()`` before the request; the duration
    is computed here. ``None`` (retry lines) prints ``-``. A line that can't be
    written is skipped; the first skip in a process logs a WARNING naming the
    folder and the exception type, never the line or headers.

    Args:
        method: HTTP method.
        url: Absolute URL or path; the host is stripped, the query kept.
        status: Status text, e.g. ``"200"``, ``"retry 502"`` or ``"ERR ..."``.
        headers: Response headers, or None when there is no response.
        started: ``time.monotonic()`` taken before the request, or None.
        token_id: Token ID from ``make_token_id``, or ``-``.
        body: Response body. Only its size in bytes is written, never its content;
            anything but ``str`` or ``bytes`` prints ``-``.
    """
    global _warned_skip  # noqa: PLW0603  # module-level state, reset by tests
    directory: Path | None = None
    try:
        directory = config.get_traffic_log_dir()
        if directory is None:
            return
        now = datetime.now().astimezone()
        parts = urlsplit(url)
        path = parts.path + ("?" + parts.query if parts.query else "")
        duration = (
            f"{round((time.monotonic() - started) * 1000)}ms"
            if started is not None
            else "-"
        )
        rate = (
            f"{_header(headers, 'x-ratelimit-resource')} "
            f"{_header(headers, 'x-ratelimit-remaining')}"
        )
        fields = [
            now.isoformat(timespec="milliseconds"),
            _HOST,
            str(os.getpid()),
            token_id,
            _command,
            f"{method} {path}",
            status,
            rate,
            _header(headers, "x-ratelimit-used"),
            _header(headers, "x-ratelimit-reset"),
            duration,
            _call_chain(),
            _body_size(body),
        ]
        # "|" separates the fields, so it must not appear inside one.
        line = " | ".join(field.replace("|", "%7C") for field in fields)
        _append(directory, now.strftime("%Y-%m-%d"), line)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        if not _warned_skip:
            _warned_skip = True
            logger.warning(
                "GitHub traffic log line skipped (%s: %s); "
                "further skipped lines are not reported",
                directory or "folder not resolved",
                type(exc).__name__,
            )
        logger.debug("Could not write traffic log line", exc_info=True)


def error_status(exc: BaseException) -> str:
    """Return ``ERR <Type>`` plus `` <status>`` when ``exc.status`` is an int.

    Args:
        exc: The exception raised by the request.

    Returns:
        Status text for the traffic line.
    """
    text = f"ERR {type(exc).__name__}"
    status = getattr(exc, "status", None)
    if isinstance(status, int):
        text += f" {status}"
    return text


def _call_chain() -> str:
    """Return the caller chain of our own packages, outermost first."""
    frame: FrameType | None = sys._getframe(1)  # pylint: disable=protected-access
    names: list[str] = []
    while frame is not None:
        module = frame.f_globals.get("__name__", "")
        qual = frame.f_code.co_qualname
        if (
            module.partition(".")[0] in _PACKAGES
            and module not in _SKIP_MODULES
            and not any(drop in qual for drop in _DROP)
        ):
            names.append(f"{module.rpartition('.')[2]}.{qual}")
        frame = frame.f_back
    return " > ".join(reversed(names))


def _body_size(body: object) -> str:
    """Return the size of ``body`` in bytes, or ``-`` if it is not ``str`` or ``bytes``."""
    if isinstance(body, str):
        return str(len(body.encode("utf-8", "replace")))
    if isinstance(body, bytes):
        return str(len(body))
    return "-"


def _header(headers: Mapping[str, Any] | None, name: str) -> str:
    """Return header ``name`` (case-insensitive), or ``-`` if missing."""
    for key, value in (headers or {}).items():
        if str(key).lower() == name:
            return str(value)
    return "-"


def _append(directory: Path, day: str, line: str) -> None:
    """Append ``line`` to the daily file in one ``os.write`` under a thread and file lock.

    Windows ``O_APPEND`` is not atomic across processes (seek, then write), so
    the file lock keeps concurrent writers from overwriting each other's lines.
    The cross-process exclusion uses the shared high-offset-byte primitive
    (``try_lock_fd`` / ``unlock_fd``); ``O_APPEND`` still writes at the end.
    Raises when the file lock cannot be taken or the write fails, so
    ``log_request`` skips the line and warns.

    Raises:
        TimeoutError: The file lock was not acquired in time.
    """
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"github_requests_{day}.log"
    data = (line + "\n").encode("utf-8")
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0)
    with _thread_lock:
        fd = os.open(path, flags)
        try:
            if not try_lock_fd(fd, _LOCK_TRIES, _LOCK_WAIT_SECONDS):
                raise TimeoutError("traffic log file lock not acquired")
            try:
                os.write(fd, data)
            finally:
                unlock_fd(fd)
        finally:
            os.close(fd)
