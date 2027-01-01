"""Unit tests for tools/traffic_log_data.py: parsing, windows, flags."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.tools._traffic_log_samples import (
    BASE,
    SOURCE,
    R,
    _line,
    _new,
    _old,
    _ts,
)
from tools.traffic_log_data import (
    BAD_FIELDS,
    BAD_TIMESTAMP,
    RESET_JUMP,
    flag_windows,
    has_rate_data,
    heuristic_windows,
    new_windows,
    normalise_path,
    parse_line,
    process_key,
    read_lines,
)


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


@pytest.mark.parametrize(("size", "expected"), [("512", 512), ("0", 0), ("-", None)])
def test_parse_reads_the_size_field(size: str, expected: int | None) -> None:
    assert _line(_new(size=size)).size == expected


@pytest.mark.parametrize("raw", [_new(), _old()])
def test_parse_line_without_a_size_field_gives_no_size(raw: str) -> None:
    assert _line(raw).size is None


def test_parse_ignores_fields_after_the_size() -> None:
    assert _line(_new(size="512") + " | b | c") == _line(_new(size="512"))


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "a | b | c",
        _old() + " | extra",
        _new().rsplit(" | ", 1)[0],
    ],
)
def test_parse_gives_the_reason_for_a_wrong_field_count(raw: str) -> None:
    assert parse_line(raw, SOURCE) == BAD_FIELDS


@pytest.mark.parametrize("raw", [_old(), _new(), _new() + " | 512"])
def test_parse_gives_the_reason_for_a_bad_timestamp(raw: str) -> None:
    assert parse_line("not-a-date" + raw[len(_ts()) :], SOURCE) == BAD_TIMESTAMP


def test_read_lines_counts_unreadable_lines_by_reason(tmp_path: Path) -> None:
    path = tmp_path / SOURCE
    bad_ts = "not-a-date" + _new()[len(_ts()) :]
    path.write_text("\n".join([_new(), "a | b", bad_ts, "c"]) + "\n", encoding="utf-8")
    skipped: Counter[str] = Counter()
    assert len(list(read_lines([path], skipped))) == 1
    assert skipped == {BAD_FIELDS: 2, BAD_TIMESTAMP: 1}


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
    windows = new_windows(lines)
    assert len(windows) == 1
    assert windows[0].logged == 2
    assert windows[0].end == datetime.fromtimestamp(R, UTC)


def test_new_windows_splits_resets_further_apart() -> None:
    lines = [_line(_new(0, reset=R)), _line(_new(1, reset=R + 10))]
    windows = new_windows(lines)
    assert len(windows) == 2
    assert windows[0].start < windows[1].start


def test_new_windows_spent_is_max_used() -> None:
    lines = [_line(_new(i, used=u)) for i, u in enumerate([5, 17, 9])]
    (window,) = new_windows(lines)
    assert window.spent == 17
    assert window.logged == 3
    assert window.explained == pytest.approx(3 / 17)


def test_new_windows_keep_304_lines_out_of_logged_but_not_out_of_spent() -> None:
    lines = [
        _line(_new(0, used=5)),
        _line(_new(1, used=17, status="304", tid="bbbb2222")),
    ]
    (window,) = new_windows(lines)
    assert window.logged_lines == lines[:1]
    assert (window.logged, window.not_modified) == (1, 1)
    assert window.spent == 17
    assert window.explained == pytest.approx(1 / 17)
    assert window.tokens == {"aaaa1111", "bbbb2222"}


def test_new_windows_lists_every_token() -> None:
    lines = [
        _line(_new(0, tid="aaaa1111")),
        _line(_new(1, tid="bbbb2222")),
    ]
    (window,) = new_windows(lines)
    assert window.tokens == {"aaaa1111", "bbbb2222"}


def test_new_windows_never_groups_core_with_search() -> None:
    lines = [_line(_new(0, resource="core")), _line(_new(1, resource="search"))]
    windows = new_windows(lines)
    assert sorted(w.resource for w in windows) == ["core", "search"]


def test_new_windows_search_window_lasts_60_seconds() -> None:
    (window,) = new_windows([_line(_new(resource="search"))])
    assert window.end - window.start == timedelta(seconds=60)
    (core,) = new_windows([_line(_new(resource="core"))])
    assert core.end - core.start == timedelta(hours=1)


def test_new_windows_ignore_lines_without_rate_data() -> None:
    lines = [_line(_new(used=None)), _line(_new(reset=None)), _line(_old())]
    assert new_windows(lines) == []


def test_new_windows_coverage_runs_from_window_start_to_last_line() -> None:
    (window,) = new_windows([_line(_new(0))])
    assert window.coverage == pytest.approx(0.5)


def test_new_windows_coverage_counts_a_trailing_304() -> None:
    lines = [_line(_new(0)), _line(_new(900, status="304"))]
    (window,) = new_windows(lines)
    assert window.last_ts == lines[1].ts
    assert window.coverage == pytest.approx(0.75)


# --- heuristic_windows -----------------------------------------------------


def test_heuristic_windows_falling_sequence_is_one_window() -> None:
    lines = [_line(_old(i, remaining=str(r))) for i, r in enumerate([4990, 4985, 4980])]
    (window,) = heuristic_windows(lines)
    assert window.fmt == "old"
    assert window.spent == 11
    assert window.logged == 3
    assert window.coverage is None
    assert window.end - window.start == timedelta(hours=1)


def test_heuristic_windows_jump_starts_new_window() -> None:
    values = [100, 90, 90 + RESET_JUMP + 1]
    lines = [_line(_old(i, remaining=str(r))) for i, r in enumerate(values)]
    windows = heuristic_windows(lines)
    assert [w.logged for w in windows] == [2, 1]
    assert [w.spent for w in windows] == [11, 1]


def test_heuristic_windows_keep_304_lines_out_of_logged_but_not_out_of_spent() -> None:
    lines = [
        _line(_old(0, remaining="4990")),
        _line(_old(1, remaining="4980", status="304")),
    ]
    (window,) = heuristic_windows(lines)
    assert window.logged_lines == lines[:1]
    assert (window.logged, window.not_modified) == (1, 1)
    assert window.spent == 11
    assert window.last_ts == lines[1].ts


def test_heuristic_windows_skip_new_format_lines() -> None:
    assert heuristic_windows([_line(_new())]) == []


# --- flag_windows ----------------------------------------------------------


def test_flag_partial_when_window_starts_before_bounds() -> None:
    windows = new_windows([_line(_new())])
    bounds = (BASE - timedelta(minutes=1), BASE + timedelta(days=1))
    flag_windows(windows, [], bounds, 90)
    assert "partial" in windows[0].flags
    assert "<90%" not in windows[0].flags


def test_flag_mixed_when_old_core_line_inside_new_window() -> None:
    windows = new_windows([_line(_new())])
    old_lines = [_line(_old(5, resource="core")), _line(_old(5, resource="search"))]
    flag_windows(windows, old_lines, _wide_bounds(), 90)
    assert "mixed" in windows[0].flags


def test_flag_not_mixed_for_old_line_of_other_resource() -> None:
    windows = new_windows([_line(_new())])
    flag_windows(windows, [_line(_old(5, resource="search"))], _wide_bounds(), 90)
    assert "mixed" not in windows[0].flags


def test_flag_over_100_when_logged_exceeds_spent() -> None:
    windows = new_windows([_line(_new(i, used=2)) for i in range(3)])
    flag_windows(windows, [], _wide_bounds(), 90)
    assert windows[0].flags == [">100%"]


def test_flag_over_100_is_not_raised_by_304_lines() -> None:
    lines = [_line(_new(i, used=2, status="304")) for i in range(3)]
    windows = new_windows([*lines, _line(_new(3, used=2)), _line(_new(4, used=2))])
    flag_windows(windows, [], _wide_bounds(), 90)
    assert windows[0].flags == []


def test_flag_below_min_only_on_new_core_windows() -> None:
    lines = [_line(_new(0, used=10)), _line(_new(0, resource="search", used=10))]
    windows = new_windows(lines)
    flag_windows(windows, [], _wide_bounds(), 90)
    flags = {w.resource: w.flags for w in windows}
    assert flags == {"core": ["<90%"], "search": []}


def test_flag_below_min_uses_min_explained_value() -> None:
    windows = new_windows([_line(_new(used=2))])
    flag_windows(windows, [], _wide_bounds(), 40)
    assert windows[0].flags == []
    flag_windows(windows, [], _wide_bounds(), 60)
    assert windows[0].flags == ["<60%"]


@pytest.mark.parametrize("count", [1, 3])
def test_flag_skips_explained_checks_when_nothing_spent(count: int) -> None:
    windows = new_windows([_line(_new(i, used=0)) for i in range(count)])
    flag_windows(windows, [], _wide_bounds(), 90)
    assert windows[0].explained is None
    assert windows[0].flags == []
