"""Unit tests for tools/traffic_log_report.py: selection, CLI."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import pytest

from tests.tools._traffic_log_samples import SOURCE, R, _line, _new, _old
from tools.traffic_log_report import main, selection_bounds

# --- selection_bounds ------------------------------------------------------


def _file(day: date) -> Path:
    return Path(f"github_requests_{day.isoformat()}.log")


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time()).astimezone()


def test_selection_bounds_with_last_starts_at_now_minus_last() -> None:
    now = datetime.now().astimezone()
    start, end = selection_bounds([_file(now.date())], timedelta(hours=2), now)
    assert start == now - timedelta(hours=2)
    assert end == now


def test_selection_bounds_without_last_starts_at_first_file_midnight() -> None:
    now = datetime.now().astimezone()
    first = now.date() - timedelta(days=3)
    start, _ = selection_bounds([_file(first), _file(now.date())], None, now)
    assert start == _midnight(first)


def test_selection_bounds_end_is_now_for_todays_file() -> None:
    now = datetime.now().astimezone()
    _, end = selection_bounds([_file(now.date())], None, now)
    assert end == now


def test_selection_bounds_end_is_next_midnight_for_past_file() -> None:
    now = datetime.now().astimezone()
    past = now.date() - timedelta(days=5)
    _, end = selection_bounds([_file(past)], None, now)
    assert end == _midnight(past + timedelta(days=1))


def test_selection_bounds_are_aware_utc() -> None:
    now = datetime.now().astimezone()
    bounds = selection_bounds([_file(now.date())], None, now)
    ts = _line(_new()).ts
    reset = datetime.fromtimestamp(R, UTC)
    for bound in bounds:
        assert bound.tzinfo is not None
        assert bound.utcoffset() == timedelta(0)
        # Comparing an aware with a naive datetime raises TypeError.
        assert bound > ts
        assert bound > reset


# --- main ------------------------------------------------------------------


def _write_log(tmp_path: Path, raws: list[str]) -> None:
    (tmp_path / SOURCE).write_text("\n".join(raws) + "\n", encoding="utf-8")


def test_main_windows_count_lines_the_command_filter_drops(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_log(
        tmp_path,
        [
            _new(0, command="x", used=3),
            _new(1, command="x", used=3),
            _new(2, command="other", used=3),
            _old(3, command="x"),
            _new(4, command="x", used=None, reset=None),
        ],
    )
    assert main(["--dir", str(tmp_path), "--all", "--command", "x"]) == 0
    out = capsys.readouterr().out
    assert "## Budget windows" in out
    assert "other 1" in out
    assert "## Lines without rate-limit headers (per hour)" in out
    assert "## By host" in out
    assert "## By token" in out


def test_main_returns_1_when_no_line_matches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_log(tmp_path, [_new(0), _old(1)])
    assert main(["--dir", str(tmp_path), "--all", "--command", "nomatch"]) == 1
    assert "No matching lines." in capsys.readouterr().err


def test_script_runs_without_the_installed_package(tmp_path: Path) -> None:
    _write_log(tmp_path, [_new(0), _old(1)])
    script = Path(__file__).resolve().parents[2] / "tools" / "traffic_log_report.py"
    # -S hides site-packages, and with them the installed package.
    result = subprocess.run(
        [sys.executable, "-S", str(script), "--dir", str(tmp_path), "--all"],
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        encoding="utf-8",
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "## Budget windows" in result.stdout
