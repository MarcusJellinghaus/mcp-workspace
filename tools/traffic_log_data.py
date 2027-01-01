"""Parse GitHub traffic-log lines and group them into budget windows.

Line formats, told apart by the field count:
    new (12 or more): timestamp | host | pid | token | command | METHOD path
              | status | resource remaining | used | reset | duration
              | call chain | response size in bytes
    old (8):  timestamp | pid | command | METHOD path | status
              | resource remaining | duration | call chain
The size is optional: without it a new line has 12 fields. Fields after the
thirteenth are ignored. Old lines show host and token as ``(old)``. Any other
line is unreadable and is counted by reason.

Endpoints are normalised so that one kind of request groups as one row:
numbers become ``{n}``, commit SHAs ``{sha}``, branch names ``{ref}``,
owner/repo ``{o}/{r}``, and query strings keep their keys only.

Budget windows (one per resource and rate-limit window):
    new format: lines grouped by resource and ``X-RateLimit-Reset``; resets
        within ``RESET_TOLERANCE`` seconds are one window. The window ends at
        the reset and lasts ``WINDOW_SECONDS`` (search 60 s, else 1 h).
    old format: lines grouped by the fall of ``X-RateLimit-Remaining``; a rise
        above ``RESET_JUMP`` starts a new window (a heuristic).
    spent     budget the headers report as used: ``max(used)`` (new),
              ``high - low + 1`` of remaining (old).
    logged    lines of the window in this log, without 304 answers: GitHub does
              not charge those to the budget.
    304       lines of the window answered with 304.
    explained logged / spent. Below 100 %: the token spent requests this log
              did not see (other tools, other machines, logging off).
    coverage  share of the window from its start to its last line, 304 answers
              included (new format only).
Windows are built from every selected line; ``--command`` and ``--filter``
narrow the rankings only. Lines without rate-limit headers never join a
window; they are counted per hour.

Flags:
    partial  the window reaches outside the selected time range.
    mixed    old-format lines of the same resource fall inside a new window.
    >100%    more lines logged than budget spent.
    <N%      new-format core window, not partial, explained below
             ``--min-explained``.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

FILE_RE = re.compile(r"github_requests_(\d{4}-\d{2}-\d{2})\.log$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
NUM_RE = re.compile(r"^\d+$")
# Segments after these hold a branch or ref name, which can contain "/".
REF_SEGMENTS = {"branches", "compare", "ref", "refs", "heads"}
# Old format: budget rises above this between two lines: a new window.
RESET_JUMP = 100
# New format: resets this many seconds apart still belong to one window.
RESET_TOLERANCE = 5
WINDOW_SECONDS = {"search": 60, "core": 3600, "graphql": 3600}
DEFAULT_WINDOW_SECONDS = 3600
OLD = "(old)"
# Reasons why a line could not be read.
BAD_FIELDS = "wrong number of fields"
BAD_TIMESTAMP = "unreadable timestamp"


@dataclass(frozen=True)
class Line:
    """One parsed traffic-log line of either format."""

    ts: datetime
    host: str
    pid: str
    token: str
    command: str
    method: str
    path: str
    status: str
    resource: str
    remaining: int | None
    used: int | None
    reset: int | None
    duration_ms: int | None
    chain: str
    source: str
    new_format: bool
    size: int | None


@dataclass
class Window:  # pylint: disable=too-many-instance-attributes
    """One rate-limit window of a resource."""

    resource: str
    fmt: str
    start: datetime
    end: datetime
    spent: int = 0
    lines: list[Line] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)

    @property
    def logged_lines(self) -> list[Line]:
        """Lines that count as logged: all but the 304 answers."""
        return [ln for ln in self.lines if ln.status != "304"]

    @property
    def logged(self) -> int:
        """Number of logged lines, 304 answers left out."""
        return len(self.logged_lines)

    @property
    def not_modified(self) -> int:
        """Number of 304 answers."""
        return len(self.lines) - self.logged

    @property
    def tokens(self) -> set[str]:
        """Tokens of all lines."""
        return {ln.token for ln in self.lines}

    @property
    def last_ts(self) -> datetime:
        """Time of the latest line, 304 answers included."""
        return max(ln.ts for ln in self.lines)

    @property
    def explained(self) -> float | None:
        """Logged lines per spent request; None when nothing was spent."""
        return self.logged / self.spent if self.spent else None

    @property
    def coverage(self) -> float | None:
        """Share of the window up to its last line; None for old windows."""
        length = (self.end - self.start).total_seconds()
        if self.fmt != "new" or length <= 0:
            return None
        return (self.last_ts - self.start).total_seconds() / length


def _int(text: str) -> int | None:
    return int(text) if text.isdigit() else None


def parse_line(raw: str, source: str) -> Line | str:
    """Parse one line of either format; for anything else return the reason.

    Only the newline is stripped: an old line with an empty call chain ends
    in ``" | "`` and must keep its eighth, empty field.
    """
    parts = raw.rstrip("\n").split(" | ")
    new_format = len(parts) >= 12
    if new_format:
        ts_text, host, pid, token, command, request, status, rate = parts[:8]
        used, reset, duration, chain = parts[8:12]
    elif len(parts) == 8:
        ts_text, pid, command, request, status, rate, duration, chain = parts
        host, token, used, reset = OLD, OLD, "-", "-"
    else:
        return BAD_FIELDS
    try:
        ts = datetime.fromisoformat(ts_text)
    except ValueError:
        return BAD_TIMESTAMP
    if ts.tzinfo is None:
        ts = ts.astimezone()
    method, _, path = request.partition(" ")
    resource, _, remaining = rate.partition(" ")
    return Line(
        ts=ts,
        host=host,
        pid=pid,
        token=token,
        command=command or "(blank)",
        method=method,
        path=path,
        status=status,
        resource=resource if resource != "-" else "(none)",
        remaining=_int(remaining),
        used=_int(used),
        reset=_int(reset),
        duration_ms=_int(duration[:-2]) if duration.endswith("ms") else None,
        chain=chain,
        source=source,
        new_format=new_format,
        size=_int(parts[12]) if len(parts) > 12 else None,
    )


def normalise_path(path: str, keep_repo: bool = False) -> str:
    """Collapse IDs, SHAs, refs and query values so similar requests group."""
    base, _, query = path.partition("?")
    segs = base.strip("/").split("/")
    out: list[str] = []
    i = 0
    while i < len(segs):
        seg = segs[i]
        if seg == "repos" and i + 2 < len(segs) and not keep_repo:
            out += ["repos", "{o}", "{r}"]
            i += 3
            continue
        if out and out[-1] in REF_SEGMENTS:
            out.append("{ref}")
            break
        if NUM_RE.match(seg):
            out.append("{n}")
        elif SHA_RE.match(seg):
            out.append("{sha}")
        else:
            out.append(seg)
        i += 1
    result = "/" + "/".join(out)
    if query:
        keys = sorted({kv.partition("=")[0] for kv in query.split("&") if kv})
        result += "?" + "&".join(keys)
    return result


def repo_of(path: str) -> str:
    """Return ``owner/repo`` of a ``/repos/...`` path, else ``(other)``."""
    segs = path.partition("?")[0].strip("/").split("/")
    if len(segs) >= 3 and segs[0] == "repos":
        return f"{segs[1]}/{segs[2]}"
    return "(graphql)" if segs[:1] == ["graphql"] else "(other)"


def read_lines(files: Iterable[Path], skipped: Counter[str]) -> Iterator[Line]:
    """Yield the parsed lines of all files.

    Unreadable lines are counted into ``skipped`` by reason; the counts are
    complete once the iterator is exhausted.
    """
    for path in files:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                parsed = parse_line(raw, path.name)
                if isinstance(parsed, Line):
                    yield parsed
                else:
                    skipped[parsed] += 1


def window_length(resource: str) -> timedelta:
    """Return the rate-limit window length of a resource."""
    return timedelta(seconds=WINDOW_SECONDS.get(resource, DEFAULT_WINDOW_SECONDS))


def has_rate_data(line: Line) -> bool:
    """Tell whether a line carries the headers its format's windows need."""
    if line.new_format:
        return line.used is not None and line.reset is not None
    return line.remaining is not None


def process_key(line: Line) -> str:
    """Return ``host pid`` (new lines) or ``file date pid`` (old lines)."""
    if line.new_format:
        return f"{line.host} {line.pid}"
    match = FILE_RE.search(line.source)
    return f"{match.group(1) if match else line.source} {line.pid}"


def window_key(line: Line, key: str) -> str:
    """Return the label a window counts per line: command, endpoint or caller."""
    if key == "endpoint":
        return f"{line.method} {normalise_path(line.path)}"
    if key == "caller":
        return chain_leaf(line.chain, 1)
    if key == "pid":
        return process_key(line)
    if key == "repo":
        return repo_of(line.path)
    return line.command


def new_windows(lines: list[Line]) -> list[Window]:
    """Group new-format lines with rate data by resource and reset time.

    A line joins the current group while its reset lies at most
    ``RESET_TOLERANCE`` seconds after the group's first reset: GitHub's reset
    value can drift by a second between responses of one window.
    """
    by_resource: dict[str, list[tuple[int, int, Line]]] = defaultdict(list)
    for ln in lines:
        if ln.new_format and ln.used is not None and ln.reset is not None:
            by_resource[ln.resource].append((ln.reset, ln.used, ln))
    windows: list[Window] = []
    for resource, items in by_resource.items():
        items.sort(key=lambda item: item[0])
        groups: list[list[tuple[int, int, Line]]] = []
        for item in items:
            if groups and item[0] - groups[-1][0][0] <= RESET_TOLERANCE:
                groups[-1].append(item)
            else:
                groups.append([item])
        for group in groups:
            end = datetime.fromtimestamp(group[0][0], UTC)
            windows.append(
                Window(
                    resource=resource,
                    fmt="new",
                    start=end - window_length(resource),
                    end=end,
                    spent=max(used for _, used, _ in group),
                    lines=[ln for _, _, ln in group],
                )
            )
    return sorted(windows, key=lambda w: w.start)


@dataclass
class _Track:
    """An old-format window being built, with its remaining values."""

    window: Window
    high: int
    low: int
    last: int


def heuristic_windows(lines: list[Line]) -> list[Window]:
    """Split old-format lines into windows by the fall of ``remaining``.

    Several windows can be open at once: two tokens (two budgets) answer
    with interleaved ``remaining`` sequences. Each line joins the open
    window whose last value is closest, unless it lies more than
    ``RESET_JUMP`` above that window's lowest value (a reset) — then it
    starts a new window. Windows close after the resource's window length.
    Small rises are parallel requests landing out of order, so a window's
    spend is ``high - low + 1``, not a sum of steps.
    """
    tracks: list[_Track] = []
    open_tracks: dict[str, list[_Track]] = defaultdict(list)
    for line in sorted(lines, key=lambda ln: ln.ts):
        if line.new_format or line.remaining is None:
            continue
        rem = line.remaining
        length = window_length(line.resource)
        active = [
            t for t in open_tracks[line.resource] if line.ts - t.window.start <= length
        ]
        candidates = [t for t in active if rem - t.low <= RESET_JUMP]
        if candidates:
            cur = min(candidates, key=lambda t: abs(t.last - rem))
            cur.high = max(cur.high, rem)
            cur.low = min(cur.low, rem)
            cur.last = rem
        else:
            window = Window(
                resource=line.resource,
                fmt="old",
                start=line.ts,
                end=line.ts + length,
            )
            cur = _Track(window, rem, rem, rem)
            tracks.append(cur)
            active.append(cur)
        cur.window.lines.append(line)
        open_tracks[line.resource] = active
    for track in tracks:
        track.window.spent = max(track.high - track.low + 1, 0)
    return [t.window for t in tracks]


def flag_windows(
    windows: list[Window],
    old_lines: list[Line],
    bounds: tuple[datetime, datetime],
    min_explained: int,
) -> None:
    """Add the ``partial``, ``mixed``, ``>100%`` and ``<N%`` flags in place."""
    old_by_resource: dict[str, list[datetime]] = defaultdict(list)
    for ln in old_lines:
        old_by_resource[ln.resource].append(ln.ts)
    for w in windows:
        partial = w.start < bounds[0] or w.end > bounds[1]
        if partial:
            w.flags.append("partial")
        if w.fmt == "new" and any(
            w.start <= ts <= w.end for ts in old_by_resource[w.resource]
        ):
            w.flags.append("mixed")
        explained = w.explained
        if explained is None:
            continue
        if explained > 1:
            w.flags.append(">100%")
        if (
            w.fmt == "new"
            and w.resource == "core"
            and not partial
            and explained < min_explained / 100
        ):
            w.flags.append(f"<{min_explained}%")


def chain_leaf(chain: str, depth: int) -> str:
    """Return the innermost ``depth`` frames of a call chain."""
    if not chain:
        return "(no chain)"
    return " > ".join(chain.split(" > ")[-depth:])
