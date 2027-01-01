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


def _section(out: str, title: str) -> list[list[str]]:
    """Return the whitespace-split lines below a section title."""
    block = out.split(f"## {title}", 1)[1].split("\n\n", 1)[0]
    return [line.split() for line in block.splitlines()[1:]]


def test_main_budget_sections_count_304_answers_apart(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_log(
        tmp_path,
        [
            _new(0, command="x", used=3),
            _new(1, command="cached", used=3, status="304"),
            _new(2, command="cached", used=3, status="304"),
        ],
    )
    assert main(["--dir", str(tmp_path), "--all"]) == 0
    out = capsys.readouterr().out

    _, header, row = _section(out, "Budget per resource")
    assert header[3:6] == ["logged", "304", "spent"]
    assert row == ["core", "new", "1", "1", "2", "3", "33%"]

    header, row = _section(out, "Budget windows")
    assert header[3:6] == ["spent", "logged", "304"]
    assert row[4:7] == ["3", "1", "2"]
    assert row[-2:] == ["x", "1"]
    assert "cached" not in row


def _write_ranking_log(tmp_path: Path) -> None:
    """Write commands a (3 lines, one 304), b (2, both 304) and c (1, 304)."""
    commands = [("c", "304"), ("a", "200"), ("b", "304"), ("a", "304")]
    commands += [("b", "304"), ("a", "200")]
    _write_log(
        tmp_path,
        [
            _new(i, command=command, status=status)
            for i, (command, status) in enumerate(commands)
        ],
    )


def test_main_rankings_show_how_many_requests_were_304(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_ranking_log(tmp_path)
    assert main(["--dir", str(tmp_path), "--all"]) == 0
    out = capsys.readouterr().out

    header, *rows = _section(out, "By command  (")
    assert header == ["count", "share", "per", "h", "304", "bytes", "avg", "key"]
    # Largest count first, 304 answers included.
    assert [(row[0], row[3], row[-1]) for row in rows] == [
        ("3", "1", "a"),
        ("2", "2", "b"),
        ("1", "1", "c"),
    ]

    _, *rows = _section(out, "By status")
    assert [(row[0], row[3], row[-1]) for row in rows] == [
        ("4", "4", "304"),
        ("2", "0", "2xx"),
    ]

    _, *rows = _section(out, "By repository")
    assert [(row[0], row[3], row[-1]) for row in rows] == [("6", "4", "o/r")]


def test_main_rest_row_counts_the_304_answers_of_cut_off_groups(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_ranking_log(tmp_path)
    assert main(["--dir", str(tmp_path), "--all", "--top", "1"]) == 0
    out = capsys.readouterr().out

    assert "## By command  (3 distinct)" in out
    _, *rows = _section(out, "By command  (")
    assert [(row[0], row[1], row[3], row[-1]) for row in rows] == [
        ("3", "50.0%", "1", "a"),
        ("3", "50.0%", "3", "(rest)"),
    ]


def _write_size_log(tmp_path: Path) -> None:
    """Write commands with sizes, in the count order many, none, mixed, big.

    ``many`` has 4 small lines, ``none`` 3 lines without a size, ``mixed`` a
    sized line, a 304 and an unsized line, ``big`` one large line.
    """
    lines = [("many", "200", "10")] * 4
    lines += [("none", "200", "-")] * 3
    lines += [("mixed", "200", "101"), ("mixed", "304", "0"), ("mixed", "200", "-")]
    lines += [("big", "200", "5000")]
    _write_log(
        tmp_path,
        [
            _new(i, command=command, status=status, size=size)
            for i, (command, status, size) in enumerate(lines)
        ],
    )


def _size_rows(out: str) -> list[tuple[str, str, str]]:
    """Return ``(key, bytes, avg)`` of the rows of the command ranking."""
    _, *rows = _section(out, "By command  (")
    return [(row[-1], row[4], row[5]) for row in rows]


def test_main_rankings_show_total_and_average_size(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_size_log(tmp_path)
    assert main(["--dir", str(tmp_path), "--all"]) == 0

    assert _size_rows(capsys.readouterr().out) == [
        ("many", "40", "10"),
        ("none", "-", "-"),
        # The 304 counts as 0 in the average, the unsized line not at all.
        ("mixed", "101", "50"),
        ("big", "5000", "5000"),
    ]


def test_main_sort_size_orders_by_total_with_unsized_groups_last(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_size_log(tmp_path)
    assert main(["--dir", str(tmp_path), "--all", "--sort", "size"]) == 0

    assert [row[0] for row in _size_rows(capsys.readouterr().out)] == [
        "big",
        "mixed",
        "many",
        "none",
    ]


def test_main_sort_size_puts_a_group_of_only_304_before_unsized_groups(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_log(
        tmp_path,
        [
            _new(0, command="none"),
            _new(1, command="none"),
            _new(2, command="cached", status="304", size="0"),
        ],
    )
    assert main(["--dir", str(tmp_path), "--all", "--sort", "size"]) == 0

    assert _size_rows(capsys.readouterr().out) == [
        ("cached", "0", "0"),
        ("none", "-", "-"),
    ]


@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        ("count", [("many", "40", "10"), ("(rest)", "5101", "1700")]),
        ("size", [("big", "5000", "5000"), ("(rest)", "141", "24")]),
    ],
)
def test_main_sort_decides_what_top_keeps(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    sort: str,
    expected: list[tuple[str, str, str]],
) -> None:
    _write_size_log(tmp_path)
    args = ["--dir", str(tmp_path), "--all", "--top", "1", "--sort", sort]
    assert main(args) == 0

    assert _size_rows(capsys.readouterr().out) == expected


def test_main_prints_a_dash_for_a_log_without_sizes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_log(tmp_path, [_new(0), _old(1)])
    assert main(["--dir", str(tmp_path), "--all", "--sort", "size"]) == 0

    assert _size_rows(capsys.readouterr().out) == [("x", "-", "-")]


def test_main_returns_1_when_no_line_matches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_log(tmp_path, [_new(0), _old(1)])
    assert main(["--dir", str(tmp_path), "--all", "--command", "nomatch"]) == 1
    assert "No matching lines." in capsys.readouterr().err


def _bad_ts() -> str:
    return "not-a-date | " + _new().split(" | ", 1)[1]


def test_main_warns_once_about_unreadable_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_log(tmp_path, [_new(0), "secret | content", "more secret", _bad_ts()])
    assert main(["--dir", str(tmp_path), "--all"]) == 0
    err = capsys.readouterr().err
    assert err.count("WARNING:") == 1
    assert "WARNING: 3 lines could not be read" in err
    assert "wrong number of fields: 2" in err
    assert "unreadable timestamp: 1" in err
    assert "secret" not in err


def test_main_counts_unreadable_lines_that_last_would_not_select(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    now = datetime.now().astimezone()
    old_line = _new().split(" | ", 1)[1]
    log = tmp_path / f"github_requests_{now.date().isoformat()}.log"
    log.write_text(
        f"{(now - timedelta(hours=5)).isoformat()} | {old_line}\nbroken\n",
        encoding="utf-8",
    )
    assert main(["--dir", str(tmp_path), "--last", "1m"]) == 1
    err = capsys.readouterr().err
    assert "WARNING: 1 lines could not be read" in err
    assert err.index("WARNING:") < err.index("No matching lines.")


def test_main_says_no_line_could_be_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_log(tmp_path, ["broken", _bad_ts()])
    assert main(["--dir", str(tmp_path), "--all"]) == 1
    err = capsys.readouterr().err
    assert err.index("WARNING:") < err.index("No line could be read.")
    assert "No matching lines." not in err


def test_main_reads_old_new_and_longer_lines_without_a_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_log(tmp_path, [_old(0), _new(1), _new(2) + " | 512"])
    assert main(["--dir", str(tmp_path), "--all"]) == 0
    captured = capsys.readouterr()
    assert "3 of 3 lines ranked" in captured.out
    assert captured.err == ""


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
