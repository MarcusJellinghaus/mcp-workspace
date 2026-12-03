"""The --output option of tools/jenkins_watch.py: copy stdout to a file.

With --output FILE (watch mode only), every line the watcher prints to stdout
is also written to FILE, the indented log-scan lines included. FILE is created
exclusively: an existing file exits 2, so two runs never share a file and a
restart never replays an old RESULT: line. Missing parent folders are created.
tools/jenkins_watch_follow.py reads the file and prints its event lines.
Also holds positive_float() (the watcher's argparse type for its timings),
Options and the build summary lines describe() / list_line().
"""

import argparse
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import time as clock_time
from pathlib import Path
from typing import TextIO, cast

from mcp_coder.utils.jenkins_operations import BuildInfo


def positive_float(value: str) -> float:
    """Parse a positive number for argparse.

    Args:
        value: Command-line text

    Returns:
        The number

    Raises:
        argparse.ArgumentTypeError: If the text is not a number or not positive
    """
    try:
        number = float(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"invalid number: '{value}'") from e
    if number <= 0:
        raise argparse.ArgumentTypeError(f"must be positive, got {value}")
    return number


@dataclass(frozen=True)
class Options:
    """What to watch and for how long. Interval in seconds, the others in minutes."""

    job: str | None
    pattern: re.Pattern[str] | None
    limit: int
    interval: float
    idle: float
    stall: float
    report: float
    log_dir: Path
    watch_only: bool = False
    issue: int | None = None
    # --since: minutes back, or a local clock time; None skips the look-back.
    since: float | clock_time | None = None


def describe(build: BuildInfo) -> str:
    """Return a one-line summary of a build."""
    return f"{build.status:<8} #{build.number}  {build.display_name}"


def list_line(build: BuildInfo) -> str:
    """Return a build's line for --list: start time, duration, summary."""
    started = build.timestamp.astimezone()
    duration = f"{build.duration_ms / 60_000:.0f} min" if build.duration_ms else ""
    return f"{started:%Y-%m-%d %H:%M}  {duration:>7}  {describe(build)}"


class Tee:
    """Write to stdout and to a copy file; used by --output."""

    def __init__(self, stream: TextIO, copy: TextIO) -> None:
        self.stream = stream
        self.copy = copy

    def write(self, text: str) -> int:
        """Write to the copy, then to the stream; return the stream's count."""
        self.copy.write(text)
        return self.stream.write(text)

    def flush(self) -> None:
        """Flush both, so a follower sees each line as it is printed."""
        self.stream.flush()
        self.copy.flush()


@contextmanager
def tee_output(
    args: argparse.Namespace, parser: argparse.ArgumentParser
) -> Iterator[None]:
    """Copy stdout to args.output while the block runs; no-op without --output.

    Exits 2 via parser.error with --list / --inspect or when the file exists.

    Args:
        args: Parsed arguments with output, list and inspect
        parser: The parser, for its error exit

    Yields:
        Nothing; sys.stdout is the Tee inside the block and restored after it
    """
    output: Path | None = args.output
    if output is None:
        yield
        return
    if args.list or args.inspect is not None:
        parser.error("--output: watch mode only, not with --list or --inspect")
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        copy = open(output, "x", encoding="utf-8")  # noqa: SIM115  # pylint: disable=consider-using-with
    except FileExistsError:
        parser.error(f"--output: {output} exists")
    stdout = sys.stdout
    sys.stdout = cast(TextIO, Tee(stdout, copy))
    try:
        yield
    finally:
        sys.stdout = stdout
        copy.close()
