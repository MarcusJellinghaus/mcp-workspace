"""Rank GitHub traffic-log lines by command, endpoint, caller and time.

Reads the daily ``github_requests_YYYY-MM-DD.log`` files written by the opt-in
traffic log (README "GitHub traffic log") and prints where the requests come
from. Stdlib only, apart from ``mcp_workspace.config`` for the default folder.

Line format:
    timestamp | pid | command | METHOD path | status | resource remaining
    | duration | call chain

Endpoints are normalised so that one kind of request groups as one row:
numbers become ``{n}``, commit SHAs ``{sha}``, branch names ``{ref}``,
owner/repo ``{o}/{r}``, and query strings keep their keys only.

"Budget drop" compares the logged requests with the fall of
``X-RateLimit-Remaining`` between consecutive lines of the same resource. A
drop larger than the number of logged lines means the token spent requests
that this log did not see (other tools, other machines, logging off).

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
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

DEFAULT_DIR = Path.home() / ".mcp_coder" / "logs" / "github_traffic"
FILE_RE = re.compile(r"github_requests_(\d{4}-\d{2}-\d{2})\.log$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
NUM_RE = re.compile(r"^\d+$")
# Segments after these hold a branch or ref name, which can contain "/".
REF_SEGMENTS = {"branches", "compare", "ref", "refs", "heads"}
# Budget rises above this between two lines: a new rate-limit window.
RESET_JUMP = 100
WINDOW_LENGTH = timedelta(hours=1, minutes=1)


@dataclass(frozen=True)
class Line:
    """One parsed traffic-log line."""

    ts: datetime
    pid: str
    command: str
    method: str
    path: str
    status: str
    resource: str
    remaining: int | None
    duration_ms: int | None
    chain: str
    source: str


def default_dir() -> Path:
    """Return the configured traffic-log folder, else the documented default."""
    try:
        from mcp_workspace import config  # noqa: PLC0415  # optional at runtime

        configured = config.get_traffic_log_dir()
    except Exception:  # noqa: BLE001  # tool must run without the package
        configured = None
    return configured if configured is not None else DEFAULT_DIR


def parse_line(raw: str, source: str) -> Line | None:
    """Parse one line; return None for lines that do not match the format."""
    parts = raw.rstrip("\n").split(" | ", 7)
    if len(parts) < 7:
        return None
    try:
        ts = datetime.fromisoformat(parts[0])
    except ValueError:
        return None
    method, _, path = parts[3].partition(" ")
    resource, _, remaining = parts[5].partition(" ")
    duration = parts[6]
    return Line(
        ts=ts,
        pid=parts[1],
        command=parts[2] or "(blank)",
        method=method,
        path=path,
        status=parts[4],
        resource=resource if resource != "-" else "(none)",
        remaining=int(remaining) if remaining.isdigit() else None,
        duration_ms=int(duration[:-2]) if duration.endswith("ms") else None,
        chain=parts[7] if len(parts) > 7 else "",
        source=source,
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
        return [p for p in files if FILE_RE.search(p.name).group(1) in wanted]  # type: ignore[union-attr]
    if args.last is not None:
        first_day = (datetime.now() - args.last).date()
        return [
            p
            for p in files
            if date.fromisoformat(FILE_RE.search(p.name).group(1)) >= first_day  # type: ignore[union-attr]
        ]
    return files[-args.days :]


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


@dataclass
class Window:
    """One rate-limit window of a resource, as seen in the headers."""

    start: datetime
    end: datetime
    high: int
    low: int
    last: int
    logged: int
    commands: Counter[str]

    @property
    def consumed(self) -> int:
        """Budget spent between the first and the last line (at least logged)."""
        return max(self.high - self.low + 1, 0)


def window_key(line: Line, key: str) -> str:
    """Return the label a window counts per line: command, endpoint or caller."""
    if key == "endpoint":
        return f"{line.method} {normalise_path(line.path)}"
    if key == "caller":
        return chain_leaf(line.chain, 1)
    if key == "pid":
        return f"{line.command} {line.pid}"
    if key == "repo":
        return repo_of(line.path)
    return line.command


def budget_windows(lines: list[Line], key: str = "command") -> dict[str, list[Window]]:
    """Split each resource's lines into rate-limit windows.

    Several windows can be open at once: two tokens (two budgets) answer
    with interleaved ``remaining`` sequences. Each line joins the open
    window whose last value is closest, unless it lies more than
    ``RESET_JUMP`` above that window's lowest value (a reset) — then it
    starts a new window. Windows older than an hour close (GitHub's window
    length). Small rises are parallel requests landing out of order, so a
    window's spend is ``high - low``, not a sum of steps.
    """
    result: dict[str, list[Window]] = defaultdict(list)
    open_windows: dict[str, list[Window]] = defaultdict(list)
    for line in lines:
        if line.remaining is None:
            continue
        rem = line.remaining
        active = [
            w for w in open_windows[line.resource] if line.ts - w.start <= WINDOW_LENGTH
        ]
        candidates = [w for w in active if rem - w.low <= RESET_JUMP]
        if candidates:
            cur = min(candidates, key=lambda w: abs(w.last - rem))
            cur.end = line.ts
            cur.high = max(cur.high, rem)
            cur.low = min(cur.low, rem)
            cur.last = rem
            cur.logged += 1
            cur.commands[window_key(line, key)] += 1
        else:
            cur = Window(
                line.ts, line.ts, rem, rem, rem, 1, Counter([window_key(line, key)])
            )
            result[line.resource].append(cur)
            active.append(cur)
        open_windows[line.resource] = active
    return result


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


def report(lines: list[Line], args: argparse.Namespace) -> None:
    """Print all sections for the selected lines."""
    total = len(lines)
    hours = hours_between(lines)
    top, width = args.top, args.width
    first, last = lines[0].ts, lines[-1].ts
    print(f"# GitHub traffic {first:%Y-%m-%d %H:%M} → {last:%Y-%m-%d %H:%M}")
    print(
        f"{total} lines over {hours:.1f} h = {total / hours:.0f}/h; "
        f"files: {', '.join(sorted({ln.source for ln in lines}))}"
    )

    windows = budget_windows(lines, args.window_key)
    print("\n## Budget per resource (from X-RateLimit-Remaining)")
    print("consumed = spend seen in the headers; unlogged = consumed - logged")
    print(
        f"{'resource':<10} {'windows':>7} {'logged':>7} {'consumed':>9} "
        f"{'unlogged':>9} {'per h':>7}"
    )
    for resource, items in sorted(windows.items()):
        logged = sum(w.logged for w in items)
        consumed = sum(w.consumed for w in items)
        print(
            f"{resource:<10} {len(items):>7} {logged:>7} {consumed:>9} "
            f"{max(consumed - logged, 0):>9} {consumed / hours:>7.0f}"
        )
    core = windows.get("core", [])
    if core:
        print(f"\n## core windows (last {args.windows})")
        print(
            f"{'start':>11}-{'end':<5} {'high':>5} {'low':>5} {'consumed':>9} "
            f"{'logged':>7}  top commands"
        )
        for w in core[-args.windows :]:
            lead = ", ".join(f"{c} {n}" for c, n in w.commands.most_common(4))
            print(
                f"{w.start:%m-%d %H:%M}-{w.end:%H:%M} {w.high:>5} {w.low:>5} "
                f"{w.consumed:>9} {w.logged:>7}  {lead}"
            )

    table(
        "By status",
        Counter(status_class(ln.status) for ln in lines),
        total,
        hours,
        top,
        width,
    )
    table("By resource", Counter(ln.resource for ln in lines), total, hours, top, width)
    table("By command", Counter(ln.command for ln in lines), total, hours, top, width)
    table(
        "By endpoint",
        Counter(
            f"{ln.method} {normalise_path(ln.path, args.keep_repo)}" for ln in lines
        ),
        total,
        hours,
        top,
        width,
    )
    table(
        "By repository",
        Counter(repo_of(ln.path) for ln in lines),
        total,
        hours,
        top,
        width,
    )
    table(
        "By entry point (outermost caller)",
        Counter(chain_entry(ln.chain) for ln in lines),
        total,
        hours,
        top,
        width,
    )
    table(
        f"By caller (innermost {args.depth} frames)",
        Counter(chain_leaf(ln.chain, args.depth) for ln in lines),
        total,
        hours,
        top,
        width,
    )
    table(
        "By command + endpoint",
        Counter(
            f"{ln.command} :: {ln.method} {normalise_path(ln.path)}" for ln in lines
        ),
        total,
        hours,
        top,
        width,
    )

    print("\n## By process (pid)")
    procs: dict[str, list[Line]] = defaultdict(list)
    for ln in lines:
        procs[f"{ln.source[16:26]} {ln.pid}"].append(ln)
    print(f"{'count':>7}  {'first':>5}-{'last':<5}  pid              command")
    for proc, proc_lines in sorted(procs.items(), key=lambda kv: -len(kv[1]))[:top]:
        print(
            f"{len(proc_lines):>7}  {proc_lines[0].ts:%H:%M}-{proc_lines[-1].ts:%H:%M}  "
            f"{proc:<16} {proc_lines[0].command}"
        )

    print(f"\n## Per {args.bucket} minutes")
    buckets: Counter[datetime] = Counter()
    commands: dict[datetime, Counter[str]] = defaultdict(Counter)
    for ln in lines:
        minute = ln.ts.minute - ln.ts.minute % args.bucket
        slot = ln.ts.replace(minute=minute, second=0, microsecond=0)
        buckets[slot] += 1
        commands[slot][ln.command] += 1
    peak = max(buckets.values())
    for slot in sorted(buckets):
        bar = "#" * max(1, round(buckets[slot] / peak * 40))
        lead = ", ".join(f"{c} {n}" for c, n in commands[slot].most_common(2))
        print(f"{slot:%m-%d %H:%M} {buckets[slot]:>5} {bar:<40} {lead}")

    durations = [ln.duration_ms for ln in lines if ln.duration_ms is not None]
    if durations:
        durations.sort()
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
    parser.add_argument("--command", help="only lines whose command contains this")
    parser.add_argument("--filter", help="only lines whose path or chain contains this")
    parser.add_argument("--top", type=int, default=15, help="rows per ranking")
    parser.add_argument("--depth", type=int, default=2, help="frames in 'By caller'")
    parser.add_argument("--bucket", type=int, default=60, choices=[5, 10, 15, 30, 60])
    parser.add_argument("--width", type=int, default=140, help="max key width")
    parser.add_argument("--windows", type=int, default=12, help="core windows shown")
    parser.add_argument(
        "--window-key",
        default="command",
        choices=["command", "endpoint", "caller", "pid", "repo"],
        help="what the core-window table counts",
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
    lines = sorted(read_lines(files), key=lambda ln: ln.ts)
    if args.last is not None:
        cutoff = datetime.now().astimezone() - args.last
        lines = [ln for ln in lines if ln.ts >= cutoff]
    if args.command:
        lines = [ln for ln in lines if args.command in ln.command]
    if args.filter:
        lines = [
            ln for ln in lines if args.filter in ln.path or args.filter in ln.chain
        ]
    if not lines:
        print("No matching lines.", file=sys.stderr)
        return 1
    report(lines, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
