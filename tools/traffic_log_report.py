"""Rank GitHub traffic-log lines and check how much of the token budget they explain.

Reads the daily ``github_requests_YYYY-MM-DD.log`` files written by the opt-in
traffic log (README "GitHub traffic log") and prints where the requests come
from. Stdlib only, apart from ``mcp_workspace.config`` for the default folder.

Usage:
    python tools/traffic_log_report.py                  # today
    python tools/traffic_log_report.py --days 3         # last 3 files
    python tools/traffic_log_report.py --last 2h        # last 2 hours
    python tools/traffic_log_report.py --date 2026-12-17 --top 25
    python tools/traffic_log_report.py --command "hub" --filter issues
    python tools/traffic_log_report.py --sort size      # largest responses first
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

if not __package__:  # run as a script: make `tools` importable
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.traffic_log_data import (
    FILE_RE,
    Line,
    Window,
    chain_leaf,
    flag_windows,
    has_rate_data,
    heuristic_windows,
    new_windows,
    normalise_path,
    process_key,
    read_lines,
    repo_of,
    window_key,
)

DEFAULT_DIR = Path.home() / ".mcp_coder" / "logs" / "github_traffic"


def default_dir() -> Path:
    """Return the configured traffic-log folder, else the documented default."""
    try:
        from mcp_workspace import config  # noqa: PLC0415  # optional at runtime

        configured = config.get_traffic_log_dir()
    except Exception:  # noqa: BLE001  # tool must run without the package
        configured = None
    return configured if configured is not None else DEFAULT_DIR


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


def hours_between(lines: list[Line]) -> float:
    """Return the span from first to last line in hours (at least 1 minute)."""
    span = (lines[-1].ts - lines[0].ts).total_seconds()
    return max(span, 60.0) / 3600


def _sizes(lines: list[Line]) -> list[int]:
    """Return the response sizes of the lines that recorded one."""
    return [ln.size for ln in lines if ln.size is not None]


def table(
    title: str,
    lines: list[Line],
    key: Callable[[Line], str],
    hours: float,
    top: int,
    width: int,
    sort: str,
) -> None:
    """Print one ranking: count, share, requests/hour, 304 answers, sizes, key.

    The count includes the 304 answers; the ``304`` column says how many.
    ``bytes`` is the total response size and ``avg`` the average, both over the
    lines that recorded a size, ``-`` when none did. ``sort`` is ``count`` or
    ``size``; by size, groups without any size come last.
    """
    groups: dict[str, list[Line]] = defaultdict(list)
    for line in lines:
        groups[key(line)].append(line)

    def rank(item: tuple[str, list[Line]]) -> tuple[bool, int]:
        if sort == "size":
            sizes = _sizes(item[1])
            return (not sizes, -sum(sizes))
        return (False, -len(item[1]))

    # A stable sort: equal groups stay in order of first appearance.
    ordered = sorted(groups.items(), key=rank)

    def row(members: list[Line], label: str) -> None:
        count = len(members)
        not_modified = sum(ln.status == "304" for ln in members)
        sizes = _sizes(members)
        total = str(sum(sizes)) if sizes else "-"
        average = str(round(sum(sizes) / len(sizes))) if sizes else "-"
        print(
            f"{count:>7} {count / len(lines):>6.1%} {count / hours:>7.1f} "
            f"{not_modified:>5} {total:>11} {average:>8}  {label}"
        )

    print(f"\n## {title}  ({len(groups)} distinct)")
    print(
        f"{'count':>7} {'share':>6} {'per h':>7} {'304':>5} "
        f"{'bytes':>11} {'avg':>8}  key"
    )
    for name, members in ordered[:top]:
        row(members, name if len(name) <= width else name[: width - 1] + "…")
    rest = [ln for _, members in ordered[top:] for ln in members]
    if rest:
        row(rest, "(rest)")


def chain_entry(chain: str) -> str:
    """Return the outermost frame of a call chain."""
    return chain.split(" > ")[0] if chain else "(no chain)"


def _share(value: float | None) -> str:
    return "-" if value is None else f"{value:.0%}"


def report_windows(
    all_lines: list[Line], bounds: tuple[datetime, datetime], args: argparse.Namespace
) -> None:
    """Print the budget sections, built from every selected line."""
    windows = new_windows(all_lines) + heuristic_windows(all_lines)
    old_lines = [ln for ln in all_lines if not ln.new_format]
    flag_windows(windows, old_lines, bounds, args.min_explained)

    print("\n## Budget per resource")
    print("spent = budget the headers report; explained = logged / spent")
    print(
        f"{'resource':<10} {'fmt':<4} {'windows':>7} {'logged':>7} {'304':>5} "
        f"{'spent':>7} {'explained':>9}"
    )
    groups: dict[tuple[str, str], list[Window]] = defaultdict(list)
    for w in windows:
        groups[(w.resource, w.fmt)].append(w)
    for (resource, fmt), items in sorted(groups.items()):
        logged = sum(w.logged for w in items)
        not_modified = sum(w.not_modified for w in items)
        spent = sum(w.spent for w in items)
        explained = logged / spent if spent else None
        print(
            f"{resource:<10} {fmt:<4} {len(items):>7} {logged:>7} {not_modified:>5} "
            f"{spent:>7} {_share(explained):>9}"
        )

    print(f"\n## Budget windows (last {args.windows} per resource, local time)")
    print(
        f"{'resource':<8} {'fmt':<4} {'start':>14}-{'end':<8} {'spent':>6} "
        f"{'logged':>6} {'304':>5} {'expl':>5} {'cover':>5} {'tokens':<17} "
        f"{'flags':<20} "
        f"top {args.window_key}"
    )
    by_resource: dict[str, list[Window]] = defaultdict(list)
    for w in sorted(windows, key=lambda w: w.start):
        by_resource[w.resource].append(w)
    for resource in sorted(by_resource):
        for w in by_resource[resource][-args.windows :]:
            counts = Counter(window_key(ln, args.window_key) for ln in w.logged_lines)
            lead = ", ".join(f"{c} {n}" for c, n in counts.most_common(4))
            print(
                f"{resource:<8} {w.fmt:<4} {w.start.astimezone():%m-%d %H:%M:%S}-"
                f"{w.end.astimezone():%H:%M:%S} {w.spent:>6} {w.logged:>6} "
                f"{w.not_modified:>5} {_share(w.explained):>5} "
                f"{_share(w.coverage):>5} "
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

    rankings: list[tuple[str, Callable[[Line], str]]] = [
        ("By status", lambda ln: status_class(ln.status)),
        ("By resource", lambda ln: ln.resource),
        ("By command", lambda ln: ln.command),
        ("By host", lambda ln: ln.host),
        ("By token", lambda ln: ln.token),
        (
            "By endpoint",
            lambda ln: f"{ln.method} {normalise_path(ln.path, args.keep_repo)}",
        ),
        ("By repository", lambda ln: repo_of(ln.path)),
        ("By entry point (outermost caller)", lambda ln: chain_entry(ln.chain)),
        (
            f"By caller (innermost {args.depth} frames)",
            lambda ln: chain_leaf(ln.chain, args.depth),
        ),
        (
            "By command + endpoint",
            lambda ln: f"{ln.command} :: {ln.method} {normalise_path(ln.path)}",
        ),
    ]
    for title, key in rankings:
        table(title, ranked, key, hours, top, width, args.sort)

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
    parser.add_argument(
        "--sort",
        default="count",
        choices=["count", "size"],
        help="order rankings by request count or total response size (default count)",
    )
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
    skipped: Counter[str] = Counter()
    all_lines = sorted(read_lines(files, skipped), key=lambda ln: ln.ts)
    if skipped:
        # Reasons and counts only: a broken line may hold anything.
        reasons = ", ".join(f"{reason}: {n}" for reason, n in skipped.most_common())
        print(
            f"WARNING: {sum(skipped.values())} lines could not be read ({reasons}); "
            "counted over the selected files, not --last",
            file=sys.stderr,
        )
        if not all_lines:
            print("No line could be read.", file=sys.stderr)
            return 1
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
