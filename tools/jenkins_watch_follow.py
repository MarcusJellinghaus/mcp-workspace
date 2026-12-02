#!/usr/bin/env python3
"""Print the event lines a ``jenkins_watch.py --output`` file gains, for the Monitor tool.

Polls FILE about once a second and prints each complete line that is an
event: a ``[HH:MM:SS] `` timestamped line or a ``  label: `` line. Log-scan
lines stay in the file. The file is opened once per poll and closed again at
once, so Windows can delete the run folder while this runs.

Progress is kept in ``<FILE>.cursor``: the byte offset of the first unread
byte, saved after every line (temp file + ``os.replace``). A restarted
follower resumes there, so it repeats at most one line and never skips one.

Exit codes:
    0  printed the ``RESULT:`` line
    1  FILE disappeared after something was read, or writing stdout failed
    2  bad arguments

Uses only the standard library, so it runs without an mcp-coder install.

Usage:
    python tools/jenkins_watch_follow.py FILE
"""

import argparse
import os
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

EVENT = re.compile(r"^(?:\[\d\d:\d\d:\d\d\] |  label: )")
RESULT = re.compile(r"^\[\d\d:\d\d:\d\d\] RESULT: ")
POLL_SECONDS = 1.0


def save_cursor(cursor_file: Path, cursor: int) -> None:
    """Replace the cursor file in one step, so a kill leaves the old or new value."""
    tmp = cursor_file.with_name(cursor_file.name + ".tmp")
    tmp.write_text(str(cursor), encoding="ascii")
    os.replace(tmp, cursor_file)


def main(
    argv: list[str] | None = None, sleep: Callable[[float], None] = time.sleep
) -> int:
    """Follow the file until its ``RESULT:`` line; return the exit code."""
    parser = argparse.ArgumentParser(
        description="Print the event lines of a jenkins_watch --output file."
    )
    parser.add_argument("file", type=Path, help="the watcher's --output file")
    args = parser.parse_args(argv)
    file: Path = args.file
    cursor_file = file.with_name(file.name + ".cursor")
    cursor = int(cursor_file.read_text(encoding="ascii")) if cursor_file.exists() else 0
    while True:
        try:
            with file.open("rb") as stream:
                stream.seek(cursor)
                data = stream.read()
        except FileNotFoundError:
            if cursor > 0:
                print(f"ERROR: {file} disappeared", file=sys.stderr)
                return 1
            data = b""
        # Only complete lines: a half-written last line is read again next poll.
        for raw in data[: data.rfind(b"\n") + 1].split(b"\n")[:-1]:
            line = raw.decode("utf-8", "replace").rstrip("\r")
            cursor += len(raw) + 1
            if EVENT.match(line):
                try:
                    print(line, flush=True)
                except OSError:
                    return 1  # cursor not saved: the next follower prints it again
            save_cursor(cursor_file, cursor)
            if RESULT.match(line):
                return 0
        sleep(POLL_SECONDS)


if __name__ == "__main__":
    # Event lines hold non-ASCII ("→"); a Windows console's cp1252 stdout would raise on them.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    sys.exit(main())
