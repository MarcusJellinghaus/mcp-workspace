"""Rank GitHub traffic-log lines and check how much of the token budget they explain.

Reads the daily ``github_requests_YYYY-MM-DD.log`` files written by the opt-in
traffic log (README "GitHub traffic log") and prints where the requests come
from. Stdlib only, apart from ``mcp_workspace.config`` for the default folder.

Line formats, told apart by the field count:
    new (12): timestamp | host | pid | token | command | METHOD path | status
              | resource remaining | used | reset | duration | call chain
    old (8):  timestamp | pid | command | METHOD path | status
              | resource remaining | duration | call chain
Old lines show host and token as ``(old)``.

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
    logged    lines of the window in this log.
    explained logged / spent. Below 100 %: the token spent requests this log
              did not see (other tools, other machines, logging off).
    coverage  share of the window from its start to its last logged line
              (new format only).
Windows are built from every selected line; ``--command`` and ``--filter``
narrow the rankings only. Lines without rate-limit headers never join a
window; they are counted per hour.

Flags:
    partial  the window reaches outside the selected time range.
    mixed    old-format lines of the same resource fall inside a new window.
    >100%    more lines logged than budget spent.
    <N%      new-format core window, not partial, explained below
             ``--min-explained``.

Usage:
    python tools/traffic_log_report.py                  # today
    python tools/traffic_log_report.py --days 3         # last 3 files
    python tools/traffic_log_report.py --last 2h        # last 2 hours
    python tools/traffic_log_report.py --date 2026-12-17 --top 25
    python tools/traffic_log_report.py --command "hub" --filter issues
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

DEFAULT_DIR = Path.home() / ".mcp_coder" / "logs" / "github_traffic"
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


@dataclass
class Window:  # pylint: disable=too-many-instance-attributes
    """One rate-limit window of a resource."""

    resource: str
    fmt: str
    start: datetime
    end: datetime
    spent: int
    logged: int
    last_ts: datetime
    tokens: set[str] = field(default_factory=set)
    counter: Counter[str] = field(default_factory=Counter)
    flags: list[str] = field(default_factory=list)

    @property
    def explained(self) -> float | None:
        """Logged lines per spent request; None when nothing was spent."""
        return self.logged / self.spent if self.spent else None

    @property
    def coverage(self) -> float | None:
        """Share of the window up to its last logged line; None for old windows."""
        length = (self.end - self.start).total_seconds()
        if self.fmt != "new" or length <= 0:
            return None
        return (self.last_ts - self.start).total_seconds() / length


def default_dir() -> Path:
    """Return the configured traffic-log folder, else the documented default."""
    try:
        from mcp_workspace import config  # noqa: PLC0415  # optional at runtime

        configured = config.get_traffic_log_dir()
    except Exception:  # noqa: BLE001  # tool must run without the package
        configured = None
    return configured if configured is not None else DEFAULT_DIR


def _int(text: str) -> int | None:
    return int(text) if text.isdigit() else None


def parse_line(raw: str, source: str) -> Line | None:
    """Parse one line of either format; return None for anything else.

    Only the newline is stripped: an old line with an empty call chain ends
    in ``" | "`` and must keep its eighth, empty field.
    """
    parts = raw.rstrip("\n").split(" | ")
    if len(parts) == 12:
        ts_text, host, pid, token, command, request, status, rate = parts[:8]
        used, reset, duration, chain = parts[8:]
    elif len(parts) == 8:
        ts_text, pid, command, request, status, rate, duration, chain = parts
        host, token, used, reset = OLD, OLD, "-", "-"
    else:
        return None
    try:
        ts = datetime.fromisoformat(ts_text)
    except ValueError:
        return None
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
        new_format=len(parts) == 12,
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


def status_class(status: str) -> str:
    """Group a status into 2xx/304/4xx/5xx/retry/ERR."""
    if status.startswith(("retry", "ERR")):
        return status.split(" ")[0]
    if status == "304":
        return "304"
    return f"{status[:1]}xx" if status[:1].isdigit() else status


def parse_duration(text: str) -> timedelta:
    """Parse ``90m``, ``2h`` or ``1d`` into a timedelta.

    Raises:
        ArgumentTypeError: If the text has another form.
    """
    match = re.fullmatch(r"(\d+)([mhd])", text)
    if not match:
        raise argparse.ArgumentTypeError(f"expected e.g. 90m, 2h, 1d: {text!r}")
    value, unit = int(match.group(1)), match.group(2)
    return timedelta(**{{"m": "minutes", "h": "hours", "d": "days"}[unit]: value})


def _file_date(path: Path) -> date:
    match = FILE_RE.search(path.name)
    if match is None:
        raise ValueError(f"not a traffic-log file name: {path.name}")
    return date.fromisoformat(match.group(1))


def select_files(folder: Path, args: argparse.Namespace) -> list[Path]:
    """Pick the log files for the requested dates."""
    files = sorted(
        (p for p in folder.glob("github_requests_*.log") if FILE_RE.search(p.name)),
        key=lambda p: p.name,
    )
    if args.all:
        return files
    if args.date:
        wanted = set(args.date)
        return [p for p in files if _file_date(p).isoformat() in wanted]
    if args.last is not None:
        first_day = (datetime.now() - args.last).date()
        return [p for p in files if _file_date(p) >= first_day]
    return files[-args.days :]


def selection_bounds(
    files: list[Path], last: timedelta | None, now: datetime
) -> tuple[datetime, datetime]:
    """Return the selected time range as aware UTC datetimes.

    Start is ``now - last``, else local midnight of the first file's date.
    End is local midnight after the last file's date, at most ``now``.
    ``now`` must be timezone-aware.
    """

    def midnight(day: date) -> datetime:
        return datetime.combine(day, time()).astimezone()

    start = now - last if last is not None else midnight(_file_date(files[0]))
    end = min(midnight(_file_date(files[-1]) + timedelta(days=1)), now)
    return start.astimezone(UTC), end.astimezone(UTC)


def read_lines(files: Iterable[Path]) -> Iterator[Line]:
    """Yield the parsed lines of all files; skip unparseable lines."""
    for path in files:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                line = parse_line(raw, path.name)
                if line is not None:
                    yield line


def hours_between(lines: list[Line]) -> float:
    """Return the span from first to last line in hours (at least 1 minute)."""
    span = (lines[-1].ts - lines[0].ts).total_seconds()
    return max(span, 60.0) / 3600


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


def new_windows(lines: list[Line], key: str) -> list[Window]:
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
                    logged=len(group),
                    last_ts=max(ln.ts for _, _, ln in group),
                    tokens={ln.token for _, _, ln in group},
                    counter=Counter(window_key(ln, key) for _, _, ln in group),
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


def heuristic_windows(lines: list[Line], key: str) -> list[Window]:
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
                spent=0,
                logged=0,
                last_ts=line.ts,
            )
            cur = _Track(window, rem, rem, rem)
            tracks.append(cur)
            active.append(cur)
        cur.window.logged += 1
        cur.window.last_ts = line.ts
        cur.window.tokens.add(line.token)
        cur.window.counter[window_key(line, key)] += 1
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


def table(
    title: str,
    counter: Counter[str],
    total: int,
    hours: float,
    top: int,
    width: int,
) -> None:
    """Print one ranking: count, share, requests/hour, key."""
    print(f"\n## {title}  ({len(counter)} distinct)")
    print(f"{'count':>7} {'share':>6} {'per h':>7}  key")
    for key, count in counter.most_common(top):
        shown = key if len(key) <= width else key[: width - 1] + "…"
        print(f"{count:>7} {count / total:>6.1%} {count / hours:>7.1f}  {shown}")
    rest = sum(counter.values()) - sum(c for _, c in counter.most_common(top))
    if rest:
        print(f"{rest:>7} {rest / total:>6.1%} {rest / hours:>7.1f}  (rest)")


def chain_entry(chain: str) -> str:
    """Return the outermost frame of a call chain."""
    return chain.split(" > ")[0] if chain else "(no chain)"


def chain_leaf(chain: str, depth: int) -> str:
    """Return the innermost ``depth`` frames of a call chain."""
    if not chain:
        return "(no chain)"
    return " > ".join(chain.split(" > ")[-depth:])


def _share(value: float | None) -> str:
    return "-" if value is None else f"{value:.0%}"


def report_windows(
    all_lines: list[Line], bounds: tuple[datetime, datetime], args: argparse.Namespace
) -> None:
    """Print the budget sections, built from every selected line."""
    windows = new_windows(all_lines, args.window_key) + heuristic_windows(
        all_lines, args.window_key
    )
    old_lines = [ln for ln in all_lines if not ln.new_format]
    flag_windows(windows, old_lines, bounds, args.min_explained)

    print("\n## Budget per resource")
    print("spent = budget the headers report; explained = logged / spent")
    print(
        f"{'resource':<10} {'fmt':<4} {'windows':>7} {'logged':>7} {'spent':>7} "
        f"{'explained':>9}"
    )
    groups: dict[tuple[str, str], list[Window]] = defaultdict(list)
    for w in windows:
        groups[(w.resource, w.fmt)].append(w)
    for (resource, fmt), items in sorted(groups.items()):
        logged = sum(w.logged for w in items)
        spent = sum(w.spent for w in items)
        explained = logged / spent if spent else None
        print(
            f"{resource:<10} {fmt:<4} {len(items):>7} {logged:>7} {spent:>7} "
            f"{_share(explained):>9}"
        )

    print(f"\n## Budget windows (last {args.windows} per resource, local time)")
    print(
        f"{'resource':<8} {'fmt':<4} {'start':>14}-{'end':<8} {'spent':>6} "
        f"{'logged':>6} {'expl':>5} {'cover':>5} {'tokens':<17} {'flags':<20} "
        f"top {args.window_key}"
    )
    by_resource: dict[str, list[Window]] = defaultdict(list)
    for w in sorted(windows, key=lambda w: w.start):
        by_resource[w.resource].append(w)
    for resource in sorted(by_resource):
        for w in by_resource[resource][-args.windows :]:
            lead = ", ".join(f"{c} {n}" for c, n in w.counter.most_common(4))
            print(
                f"{resource:<8} {w.fmt:<4} {w.start.astimezone():%m-%d %H:%M:%S}-"
                f"{w.end.astimezone():%H:%M:%S} {w.spent:>6} {w.logged:>6} "
                f"{_share(w.explained):>5} {_share(w.coverage):>5} "
                f"{','.join(sorted(w.tokens)):<17} {','.join(w.flags):<20} {lead}"
            )

    print("\n## Lines without rate-limit headers (per hour)")
    hours: Counter[str] = Counter(
        f"{ln.ts:%Y-%m-%d %H}:00" for ln in all_lines if not has_rate_data(ln)
    )
    if not hours:
        print("(none)")
    for hour in sorted(hours):
        print(f"{hour} {hours[hour]:>7}")


def report(
    all_lines: list[Line],
    ranked: list[Line],
    bounds: tuple[datetime, datetime],
    args: argparse.Namespace,
) -> None:
    """Print all sections: windows from ``all_lines``, rankings from ``ranked``."""
    total = len(ranked)
    hours = hours_between(ranked)
    top, width = args.top, args.width
    first, last = ranked[0].ts, ranked[-1].ts
    print(f"# GitHub traffic {first:%Y-%m-%d %H:%M} → {last:%Y-%m-%d %H:%M}")
    print(
        f"{total} of {len(all_lines)} lines ranked over {hours:.1f} h = "
        f"{total / hours:.0f}/h; files: "
        f"{', '.join(sorted({ln.source for ln in all_lines}))}"
    )

    report_windows(all_lines, bounds, args)

    rankings: list[tuple[str, Counter[str]]] = [
        ("By status", Counter(status_class(ln.status) for ln in ranked)),
        ("By resource", Counter(ln.resource for ln in ranked)),
        ("By command", Counter(ln.command for ln in ranked)),
        ("By host", Counter(ln.host for ln in ranked)),
        ("By token", Counter(ln.token for ln in ranked)),
        (
            "By endpoint",
            Counter(
                f"{ln.method} {normalise_path(ln.path, args.keep_repo)}"
                for ln in ranked
            ),
        ),
        ("By repository", Counter(repo_of(ln.path) for ln in ranked)),
        (
            "By entry point (outermost caller)",
            Counter(chain_entry(ln.chain) for ln in ranked),
        ),
        (
            f"By caller (innermost {args.depth} frames)",
            Counter(chain_leaf(ln.chain, args.depth) for ln in ranked),
        ),
        (
            "By command + endpoint",
            Counter(
                f"{ln.command} :: {ln.method} {normalise_path(ln.path)}"
                for ln in ranked
            ),
        ),
    ]
    for title, counter in rankings:
        table(title, counter, total, hours, top, width)

    print("\n## By process (host or file date, pid)")
    procs: dict[str, list[Line]] = defaultdict(list)
    for ln in ranked:
        procs[process_key(ln)].append(ln)
    print(f"{'count':>7}  {'first':>5}-{'last':<5}  {'process':<24} command")
    for proc, proc_lines in sorted(procs.items(), key=lambda kv: -len(kv[1]))[:top]:
        print(
            f"{len(proc_lines):>7}  {proc_lines[0].ts:%H:%M}-{proc_lines[-1].ts:%H:%M}  "
            f"{proc:<24} {proc_lines[0].command}"
        )

    print(f"\n## Per {args.bucket} minutes")
    buckets: Counter[datetime] = Counter()
    commands: dict[datetime, Counter[str]] = defaultdict(Counter)
    for ln in ranked:
        minute = ln.ts.minute - ln.ts.minute % args.bucket
        slot = ln.ts.replace(minute=minute, second=0, microsecond=0)
        buckets[slot] += 1
        commands[slot][ln.command] += 1
    peak = max(buckets.values())
    for slot in sorted(buckets):
        bar = "#" * max(1, round(buckets[slot] / peak * 40))
        lead = ", ".join(f"{c} {n}" for c, n in commands[slot].most_common(2))
        print(f"{slot:%m-%d %H:%M} {buckets[slot]:>5} {bar:<40} {lead}")

    durations = sorted(ln.duration_ms for ln in ranked if ln.duration_ms is not None)
    if durations:
        print(
            f"\nDuration ms: median {durations[len(durations) // 2]}, "
            f"p95 {durations[int(len(durations) * 0.95)]}, max {durations[-1]}"
        )


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--dir", type=Path, help="log folder (default: from config.toml)"
    )
    when = parser.add_mutually_exclusive_group()
    when.add_argument(
        "--days", type=int, default=1, help="last N daily files (default 1)"
    )
    when.add_argument("--date", action="append", help="YYYY-MM-DD, repeatable")
    when.add_argument(
        "--last", type=parse_duration, help="time window, e.g. 90m, 2h, 1d"
    )
    when.add_argument("--all", action="store_true", help="every file")
    parser.add_argument("--command", help="rank only lines whose command contains this")
    parser.add_argument(
        "--filter", help="rank only lines whose path or chain contains this"
    )
    parser.add_argument("--top", type=int, default=15, help="rows per ranking")
    parser.add_argument("--depth", type=int, default=2, help="frames in 'By caller'")
    parser.add_argument("--bucket", type=int, default=60, choices=[5, 10, 15, 30, 60])
    parser.add_argument("--width", type=int, default=140, help="max key width")
    parser.add_argument(
        "--windows", type=int, default=12, help="windows shown per resource"
    )
    parser.add_argument(
        "--window-key",
        default="command",
        choices=["command", "endpoint", "caller", "pid", "repo"],
        help="what the window table counts",
    )
    parser.add_argument(
        "--min-explained",
        type=int,
        default=90,
        help="flag new core windows explained below this percent (default 90)",
    )
    parser.add_argument(
        "--keep-repo", action="store_true", help="keep owner/repo in endpoints"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the report; return the exit code."""
    args = build_parser().parse_args(argv)
    folder = args.dir or default_dir()
    files = select_files(folder, args)
    if not files:
        print(f"No traffic-log files selected in {folder}", file=sys.stderr)
        return 1
    now = datetime.now().astimezone()
    all_lines = sorted(read_lines(files), key=lambda ln: ln.ts)
    if args.last is not None:
        cutoff = now - args.last
        all_lines = [ln for ln in all_lines if ln.ts >= cutoff]
    ranked = all_lines
    if args.command:
        ranked = [ln for ln in ranked if args.command in ln.command]
    if args.filter:
        ranked = [
            ln for ln in ranked if args.filter in ln.path or args.filter in ln.chain
        ]
    if not ranked:
        print("No matching lines.", file=sys.stderr)
        return 1
    report(all_lines, ranked, selection_bounds(files, args.last, now), args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
