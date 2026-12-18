"""Unit tests for tools/traffic_log_report.py: parsing, windows, flags, CLI."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import pytest

from tools.traffic_log_report import (
    RESET_JUMP,
    Line,
    flag_windows,
    has_rate_data,
    heuristic_windows,
    main,
    new_windows,
    normalise_path,
    parse_line,
    process_key,
    selection_bounds,
)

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
) -> str:
    return " | ".join(
        [
            _ts(offset_s),
            host,
            pid,
            tid,
            command,
            "GET /repos/o/r/issues/1",
            "200",
            f"{resource} {remaining}",
            "-" if used is None else str(used),
            "-" if reset is None else str(reset),
            "12ms",
            chain,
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
) -> str:
    return " | ".join(
        [
            _ts(offset_s),
            pid,
            command,
            "GET /repos/o/r/pulls/2",
            "200",
            f"{resource} {remaining}",
            "9ms",
            chain,
        ]
    )


def _line(raw: str) -> Line:
    parsed = parse_line(raw + "\n", SOURCE)
    assert parsed is not None
    return parsed


def _wide_bounds() -> tuple[datetime, datetime]:
    return BASE - timedelta(days=1), BASE + timedelta(days=1)


# --- parsing ---------------------------------------------------------------


def test_parse_new_line_gives_all_fields() -> None:
    line = _line(_new(used=7, tid="bbbb2222", host="box", pid="42"))
    assert line.new_format
    assert line.host == "box"
    assert line.pid == "42"
    assert line.token == "bbbb2222"
    assert line.command == "x"
    assert (line.method, line.path) == ("GET", "/repos/o/r/issues/1")
    assert line.status == "200"
    assert (line.resource, line.remaining) == ("core", 4990)
    assert (line.used, line.reset) == (7, R)
    assert line.duration_ms == 12
    assert line.chain == "mod.fn"
    assert line.ts == BASE


def test_parse_new_line_dash_used_and_reset_give_none() -> None:
    line = _line(_new(used=None, reset=None))
    assert line.used is None
    assert line.reset is None


def test_parse_old_line_marks_host_and_token_old() -> None:
    line = _line(_old())
    assert not line.new_format
    assert line.host == "(old)"
    assert line.token == "(old)"
    assert (line.used, line.reset) == (None, None)
    assert line.pid == "222"
    assert line.remaining == 4990


def test_parse_old_line_with_empty_chain_stays_old_format() -> None:
    raw = _old(chain="")
    assert raw.endswith(" | ")
    line = _line(raw)
    assert not line.new_format
    assert line.chain == ""
    assert line.duration_ms == 9


@pytest.mark.parametrize(
    "raw",
    [
        "a | b | c",
        _new() + " | extra",
        "not-a-date" + _old()[len(_ts()) :],
        "not-a-date" + _new()[len(_ts()) :],
    ],
)
def test_parse_rejects_other_field_counts_and_bad_timestamps(raw: str) -> None:
    assert parse_line(raw, SOURCE) is None


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/repos/o/r/issues/123", "/repos/{o}/{r}/issues/{n}"),
        ("/repos/o/r/commits/" + "a" * 40, "/repos/{o}/{r}/commits/{sha}"),
        ("/repos/o/r/branches/feature/x", "/repos/{o}/{r}/branches/{ref}"),
        ("/search/issues?q=x&per_page=5", "/search/issues?per_page&q"),
        ("/graphql", "/graphql"),
    ],
)
def test_normalise_path_collapses_ids(path: str, expected: str) -> None:
    assert normalise_path(path) == expected


def test_has_rate_data_false_without_used_and_reset() -> None:
    assert not has_rate_data(_line(_new(used=None, reset=None)))
    assert not has_rate_data(_line(_old(remaining="-")))
    assert has_rate_data(_line(_new()))
    assert has_rate_data(_line(_old()))


def test_process_key_uses_host_or_file_date() -> None:
    assert process_key(_line(_new(host="box", pid="7"))) == "box 7"
    assert process_key(_line(_old(pid="9"))) == f"{SOURCE[16:26]} 9"


# --- new_windows -----------------------------------------------------------


def test_new_windows_merges_resets_within_tolerance() -> None:
    lines = [_line(_new(0, reset=R)), _line(_new(1, reset=R + 3))]
    windows = new_windows(lines, "command")
    assert len(windows) == 1
    assert windows[0].logged == 2
    assert windows[0].end == datetime.fromtimestamp(R, UTC)


def test_new_windows_splits_resets_further_apart() -> None:
    lines = [_line(_new(0, reset=R)), _line(_new(1, reset=R + 10))]
    windows = new_windows(lines, "command")
    assert len(windows) == 2
    assert windows[0].start < windows[1].start


def test_new_windows_spent_is_max_used() -> None:
    lines = [_line(_new(i, used=u)) for i, u in enumerate([5, 17, 9])]
    (window,) = new_windows(lines, "command")
    assert window.spent == 17
    assert window.logged == 3
    assert window.explained == pytest.approx(3 / 17)


def test_new_windows_lists_every_token() -> None:
    lines = [
        _line(_new(0, tid="aaaa1111")),
        _line(_new(1, tid="bbbb2222")),
    ]
    (window,) = new_windows(lines, "command")
    assert window.tokens == {"aaaa1111", "bbbb2222"}


def test_new_windows_never_groups_core_with_search() -> None:
    lines = [_line(_new(0, resource="core")), _line(_new(1, resource="search"))]
    windows = new_windows(lines, "command")
    assert sorted(w.resource for w in windows) == ["core", "search"]


def test_new_windows_search_window_lasts_60_seconds() -> None:
    (window,) = new_windows([_line(_new(resource="search"))], "command")
    assert window.end - window.start == timedelta(seconds=60)
    (core,) = new_windows([_line(_new(resource="core"))], "command")
    assert core.end - core.start == timedelta(hours=1)


def test_new_windows_ignore_lines_without_rate_data() -> None:
    lines = [_line(_new(used=None)), _line(_new(reset=None)), _line(_old())]
    assert new_windows(lines, "command") == []


def test_new_windows_coverage_runs_from_window_start_to_last_line() -> None:
    (window,) = new_windows([_line(_new(0))], "command")
    assert window.coverage == pytest.approx(0.5)


# --- heuristic_windows -----------------------------------------------------


def test_heuristic_windows_falling_sequence_is_one_window() -> None:
    lines = [_line(_old(i, remaining=str(r))) for i, r in enumerate([4990, 4985, 4980])]
    (window,) = heuristic_windows(lines, "command")
    assert window.fmt == "old"
    assert window.spent == 11
    assert window.logged == 3
    assert window.coverage is None
    assert window.end - window.start == timedelta(hours=1)


def test_heuristic_windows_jump_starts_new_window() -> None:
    values = [100, 90, 90 + RESET_JUMP + 1]
    lines = [_line(_old(i, remaining=str(r))) for i, r in enumerate(values)]
    windows = heuristic_windows(lines, "command")
    assert [w.logged for w in windows] == [2, 1]
    assert [w.spent for w in windows] == [11, 1]


def test_heuristic_windows_skip_new_format_lines() -> None:
    assert heuristic_windows([_line(_new())], "command") == []


# --- flag_windows ----------------------------------------------------------


def test_flag_partial_when_window_starts_before_bounds() -> None:
    windows = new_windows([_line(_new())], "command")
    bounds = (BASE - timedelta(minutes=1), BASE + timedelta(days=1))
    flag_windows(windows, [], bounds, 90)
    assert "partial" in windows[0].flags
    assert "<90%" not in windows[0].flags


def test_flag_mixed_when_old_core_line_inside_new_window() -> None:
    windows = new_windows([_line(_new())], "command")
    old_lines = [_line(_old(5, resource="core")), _line(_old(5, resource="search"))]
    flag_windows(windows, old_lines, _wide_bounds(), 90)
    assert "mixed" in windows[0].flags


def test_flag_not_mixed_for_old_line_of_other_resource() -> None:
    windows = new_windows([_line(_new())], "command")
    flag_windows(windows, [_line(_old(5, resource="search"))], _wide_bounds(), 90)
    assert "mixed" not in windows[0].flags


def test_flag_over_100_when_logged_exceeds_spent() -> None:
    windows = new_windows([_line(_new(i, used=2)) for i in range(3)], "command")
    flag_windows(windows, [], _wide_bounds(), 90)
    assert windows[0].flags == [">100%"]


def test_flag_below_min_only_on_new_core_windows() -> None:
    lines = [_line(_new(0, used=10)), _line(_new(0, resource="search", used=10))]
    windows = new_windows(lines, "command")
    flag_windows(windows, [], _wide_bounds(), 90)
    flags = {w.resource: w.flags for w in windows}
    assert flags == {"core": ["<90%"], "search": []}


def test_flag_below_min_uses_min_explained_value() -> None:
    windows = new_windows([_line(_new(used=2))], "command")
    flag_windows(windows, [], _wide_bounds(), 40)
    assert windows[0].flags == []
    flag_windows(windows, [], _wide_bounds(), 60)
    assert windows[0].flags == ["<60%"]


@pytest.mark.parametrize("count", [1, 3])
def test_flag_skips_explained_checks_when_nothing_spent(count: int) -> None:
    windows = new_windows([_line(_new(i, used=0)) for i in range(count)], "command")
    flag_windows(windows, [], _wide_bounds(), 90)
    assert windows[0].explained is None
    assert windows[0].flags == []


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
