"""Tests for the pure work-order ranking in ``workflows.work_order``."""

from collections.abc import Callable

import pytest

from mcp_workspace.workflows.work_order import (
    WorkRank,
    critical_chain,
    rank_work,
    unit_weight,
)

Row = tuple[str, bool, int, float, bool, bool]

CASES: list[tuple[str, dict[str, object], list[Row], list[str]]] = [
    (
        "chain",
        {"nodes": ["a", "b", "c"], "edges": [("a", "b"), ("b", "c")]},
        [
            ("a", False, 2, 3.0, True, False),
            ("b", True, 1, 2.0, True, False),
            ("c", True, 0, 1.0, True, False),
        ],
        ["a", "b", "c"],
    ),
    (
        "diamond",
        {
            "nodes": ["a", "b", "c", "d"],
            "edges": [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d")],
        },
        [
            ("a", False, 3, 3.0, True, False),
            ("b", True, 1, 2.0, True, False),
            ("c", True, 1, 2.0, True, False),
            ("d", True, 0, 1.0, True, False),
        ],
        ["a", "b", "d"],
    ),
    (
        "two_roots",
        {
            "nodes": ["x", "y", "a", "b", "c"],
            "edges": [("x", "y"), ("a", "b"), ("b", "c")],
        },
        [
            ("a", False, 2, 3.0, True, False),
            ("x", False, 1, 2.0, False, False),
            ("b", True, 1, 2.0, True, False),
            ("y", True, 0, 1.0, False, False),
            ("c", True, 0, 1.0, True, False),
        ],
        ["a", "b", "c"],
    ),
    (
        "external_open_blocker",
        {"nodes": ["a", "b"], "edges": [("x", "a")]},
        [
            ("b", False, 0, 1.0, False, False),
            ("a", True, 0, 1.0, False, False),
        ],
        [],
    ),
    (
        "external_closed_blocker",
        {"nodes": ["a", "b"], "edges": [("x", "a")], "closed": {"x"}},
        [
            ("a", False, 0, 1.0, False, False),
            ("b", False, 0, 1.0, False, False),
        ],
        [],
    ),
    (
        "closed_child",
        {
            "nodes": ["a", "b", "c"],
            "edges": [("a", "b"), ("b", "c")],
            "closed": {"b"},
        },
        [
            ("a", False, 0, 1.0, False, False),
            ("c", False, 0, 1.0, False, False),
        ],
        [],
    ),
    (
        "cycle",
        {"nodes": ["a", "b", "c"], "edges": [("a", "b"), ("b", "a"), ("b", "c")]},
        [
            ("b", True, 1, 2.0, True, True),
            ("a", True, 0, 1.0, False, True),
            ("c", True, 0, 1.0, True, False),
        ],
        ["b", "c"],
    ),
    (
        "self_loop",
        {"nodes": ["a"], "edges": [("a", "a")]},
        [("a", True, 0, 1.0, False, True)],
        [],
    ),
    (
        "duplicates",
        {
            "nodes": ["a", "b", "a", "c"],
            "edges": [("a", "b"), ("a", "b"), ("b", "c")],
        },
        [
            ("a", False, 2, 3.0, True, False),
            ("b", True, 1, 2.0, True, False),
            ("c", True, 0, 1.0, True, False),
        ],
        ["a", "b", "c"],
    ),
    (
        "duplicate_node_first_position_wins",
        {"nodes": ["b", "a", "b"], "edges": []},
        [
            ("b", False, 0, 1.0, False, False),
            ("a", False, 0, 1.0, False, False),
        ],
        [],
    ),
    (
        "extra_blocked",
        {"nodes": ["a", "b"], "edges": [], "extra_blocked": ["a"]},
        [
            ("b", False, 0, 1.0, False, False),
            ("a", True, 0, 1.0, False, False),
        ],
        [],
    ),
    (
        "weighted_path",
        {
            "nodes": ["a", "b"],
            "edges": [("a", "b")],
            "weights": {"a": 2.0, "b": 0.5},
        },
        [
            ("a", False, 1, 2.5, True, False),
            ("b", True, 0, 0.5, True, False),
        ],
        ["a", "b"],
    ),
    (
        "tie_break_epic_order",
        {"nodes": ["c", "a", "b"], "edges": []},
        [
            ("c", False, 0, 1.0, False, False),
            ("a", False, 0, 1.0, False, False),
            ("b", False, 0, 1.0, False, False),
        ],
        [],
    ),
    (
        "two_equal_longest_chains",
        {"nodes": ["c", "d", "a", "b"], "edges": [("c", "d"), ("a", "b")]},
        [
            ("c", False, 1, 2.0, True, False),
            ("a", False, 1, 2.0, True, False),
            ("d", True, 0, 1.0, True, False),
            ("b", True, 0, 1.0, True, False),
        ],
        ["c", "d"],
    ),
    (
        "zero_weight_root",
        {
            "nodes": ["a", "b", "c"],
            "edges": [("a", "b"), ("b", "c")],
            "weights": {"a": 0.0},
        },
        [
            ("a", False, 2, 2.0, True, False),
            ("b", True, 1, 2.0, True, False),
            ("c", True, 0, 1.0, True, False),
        ],
        ["a", "b", "c"],
    ),
    (
        "single_node_longest_chain",
        {"nodes": ["a", "b"], "edges": []},
        [
            ("a", False, 0, 1.0, False, False),
            ("b", False, 0, 1.0, False, False),
        ],
        [],
    ),
]


def _args(
    spec: dict[str, object],
) -> tuple[
    list[str],
    list[tuple[str, str]],
    Callable[[str], bool],
    Callable[[str], float],
]:
    nodes = list(spec["nodes"])  # type: ignore[call-overload]
    edges = list(spec["edges"])  # type: ignore[call-overload]
    closed = set(spec.get("closed", set()))  # type: ignore[call-overload]
    weights = dict(spec.get("weights", {}))  # type: ignore[call-overload]

    def is_open(key: str) -> bool:
        return key not in closed

    def weight(key: str) -> float:
        return float(weights.get(key, 1.0))

    return nodes, edges, is_open, weight


def _row(rank: WorkRank[str]) -> Row:
    return (
        rank.key,
        rank.blocked,
        rank.blocks_count,
        rank.path,
        rank.on_critical_path,
        rank.in_cycle,
    )


@pytest.mark.parametrize(
    ("spec", "expected_rows", "expected_chain"),
    [pytest.param(spec, rows, chain, id=name) for name, spec, rows, chain in CASES],
)
def test_rank_work_and_critical_chain(
    spec: dict[str, object], expected_rows: list[Row], expected_chain: list[str]
) -> None:
    nodes, edges, is_open, weight = _args(spec)
    extra_blocked = list(spec.get("extra_blocked", []))  # type: ignore[call-overload]

    ranks = rank_work(nodes, edges, is_open, weight, extra_blocked)
    chain = critical_chain(nodes, edges, is_open, weight)

    assert [_row(r) for r in ranks] == expected_rows
    assert chain == expected_chain


def test_unit_weight_is_one() -> None:
    assert unit_weight("anything") == 1.0


def test_default_weight_gives_chain_depth() -> None:
    ranks = rank_work(["a", "b"], [("a", "b")], lambda _: True)

    assert [(r.key, r.path) for r in ranks] == [("a", 2.0), ("b", 1.0)]


def test_edges_accept_a_one_shot_iterator() -> None:
    edges = iter([("a", "b"), ("b", "c")])

    ranks = rank_work(["a", "b", "c"], edges, lambda _: True)

    assert [(r.key, r.blocks_count) for r in ranks] == [("a", 2), ("b", 1), ("c", 0)]


def test_is_open_only_asked_about_nodes_and_blockers_of_open_nodes() -> None:
    states = {"a": True, "b": False, "x": True}
    asked: list[str] = []

    def is_open(key: str) -> bool:
        asked.append(key)
        return states[key]

    # "z" is outside the set (edge ignored); "y" blocks only the closed "b".
    ranks = rank_work(["a", "b"], [("a", "z"), ("y", "b"), ("x", "a")], is_open)

    assert set(asked) <= {"a", "b", "x"}
    assert [(r.key, r.blocked) for r in ranks] == [("a", True)]


def test_long_chain_does_not_hit_recursion_limit() -> None:
    nodes = [f"n{i}" for i in range(500)]
    edges = list(zip(nodes, nodes[1:], strict=False))

    ranks = rank_work(nodes, edges, lambda _: True)

    assert ranks[0].key == "n0"
    assert ranks[0].path == 500.0
    assert ranks[0].blocks_count == 499


def test_work_rank_is_frozen() -> None:
    rank = WorkRank("a", False, 0, 1.0, False, False)

    with pytest.raises(AttributeError):
        rank.key = "b"  # type: ignore[misc]
