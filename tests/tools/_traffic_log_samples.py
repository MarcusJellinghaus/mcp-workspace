"""Sample traffic-log lines for the tests of the traffic-log tools."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tools.traffic_log_data import Line, parse_line

R = 1_750_000_000  # X-RateLimit-Reset of the test window, epoch seconds
BASE = datetime.fromtimestamp(R, UTC) - timedelta(minutes=30)
SOURCE = f"github_requests_{BASE.astimezone():%Y-%m-%d}.log"


def _ts(offset_s: float = 0) -> str:
    moment = BASE + timedelta(seconds=offset_s)
    return moment.astimezone().isoformat(timespec="milliseconds")


def _new(
    offset_s: float = 0,
    *,
    resource: str = "core",
    remaining: str = "4990",
    used: int | None = 10,
    reset: int | None = R,
    tid: str = "aaaa1111",
    command: str = "x",
    host: str = "hostA",
    pid: str = "111",
    chain: str = "mod.fn",
    status: str = "200",
    size: str | None = None,
) -> str:
    return " | ".join(
        [
            _ts(offset_s),
            host,
            pid,
            tid,
            command,
            "GET /repos/o/r/issues/1",
            status,
            f"{resource} {remaining}",
            "-" if used is None else str(used),
            "-" if reset is None else str(reset),
            "12ms",
            chain,
            *([] if size is None else [size]),
        ]
    )


def _old(
    offset_s: float = 0,
    *,
    resource: str = "core",
    remaining: str = "4990",
    command: str = "x",
    pid: str = "222",
    chain: str = "mod.fn",
    status: str = "200",
) -> str:
    return " | ".join(
        [
            _ts(offset_s),
            pid,
            command,
            "GET /repos/o/r/pulls/2",
            status,
            f"{resource} {remaining}",
            "9ms",
            chain,
        ]
    )


def _line(raw: str) -> Line:
    parsed = parse_line(raw + "\n", SOURCE)
    assert isinstance(parsed, Line)
    return parsed
