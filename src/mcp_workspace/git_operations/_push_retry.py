"""Retry a git push that failed with a transient GitHub error.

GitHub occasionally fails a push it accepts moments later: HTTP 500, 502,
503 or 504, or a ``[remote rejected]`` whose whole reason is ``(failed)``.
Only those failures are retried, and they are recognised from git's stderr
alone, never from the exit code: every other failure (rejection, hook
decline, stale lease, authentication, timeout) reaches the caller after one
attempt.

A push gets ``attempts`` tries (default 2). The waits between them are 5,
15 and 30 s, then 60 s for each further retry. Each retry logs one WARNING,
because a recovered failure must stay visible (it marks the Jenkins build
unstable) rather than pass silently.
"""

import re
import time
from collections.abc import Callable
from typing import Any, TypeVar

from git.exc import GitCommandError

from mcp_workspace.utils.url_credentials import scrub_credentials

from .core import logger

T = TypeVar("T")

_RETRY_WAITS: tuple[float, ...] = (5.0, 15.0, 30.0, 60.0)

_TRANSIENT = re.compile(
    r"\[remote rejected\] .*\((?:Internal Server Error|failed)\)"
    r"|The requested URL returned error: 50[0234]\b"
    r"|RPC failed; HTTP 50[0234]\b"
)


def _match_transient(stderr: str | None) -> str | None:
    """Find the stderr line that shows a transient push failure.

    The search is per line and not anchored to the line start, because
    GitPython decorates stderr with a leading ``stderr: '`` prefix.

    Returns:
        The first matching line, stripped, or None if no line matches.
    """
    for line in (stderr or "").splitlines():
        if _TRANSIENT.search(line):
            return line.strip()
    return None


def check_attempts(attempts: int) -> None:
    """Reject an attempt count below 1.

    Raises:
        ValueError: If ``attempts`` is below 1.
    """
    if attempts < 1:
        raise ValueError(f"attempts must be at least 1, got {attempts}")


def retry_push(fn: Callable[..., T], *args: Any, attempts: int = 2) -> T:
    """Call a push function, retrying it on a transient GitHub failure.

    A transient failure is a transient rejection or HTTP 500/502/503/504.
    Handles both push mechanisms: GitPython raises ``GitCommandError``,
    ``run_git_timed`` returns a dict whose ``stderr`` is checked only when
    ``success`` is False. The last attempt runs outside the loop, so its
    exception or result reaches the caller unchanged.

    Args:
        fn: The push callable.
        *args: Positional arguments passed to ``fn`` on every attempt.
        attempts: The total number of calls; a value below 1 raises
            ``ValueError``.

    Returns:
        Whatever ``fn`` returns on the first attempt without a transient
        failure, or on the last attempt.

    Raises:
        GitCommandError: Re-raised at once unless it shows a transient
            failure; from the last attempt, raised as is.
    """
    check_attempts(attempts)
    for i in range(attempts - 1):
        wait = _RETRY_WAITS[min(i, len(_RETRY_WAITS) - 1)]
        try:
            result = fn(*args)
        except GitCommandError as e:
            line = _match_transient(e.stderr)
            if line is None:
                raise
        else:
            line = None
            if isinstance(result, dict) and not result["success"]:
                line = _match_transient(result["stderr"])
            if line is None:
                return result
        logger.warning(
            "transient push failure (attempt %d of %d), retrying in %g s: %s",
            i + 1,
            attempts,
            wait,
            scrub_credentials(line),
        )
        time.sleep(wait)
    return fn(*args)
