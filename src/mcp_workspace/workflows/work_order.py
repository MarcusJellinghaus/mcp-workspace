"""Work-order ranking for a set of dependent work items.

Pure algorithm: no I/O, no GitHub types. Nodes are any hashable key;
edges are ``(blocker, blocked)`` pairs. Consumers decide what a node is,
which nodes are open and what an item weighs — weight *policy* belongs to
the consumer, this module only applies the ``weight`` callable it is given.
"""

from collections import deque
from collections.abc import Callable, Collection, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

K = TypeVar("K", bound=Hashable)

Weight = Callable[[K], float]


def unit_weight(_: object) -> float:
    """Return 1.0 for every node, so ``path`` is the chain depth."""
    return 1.0


@dataclass(frozen=True)
class WorkRank(Generic[K]):
    """Ranking metrics for one open node.

    Attributes:
        key: The node key.
        blocked: Has an open blocker, inside or outside the node set
            (cycle edges and self-loops included), or is listed in
            ``extra_blocked``.
        blocks_count: Number of open nodes in the set transitively waiting
            behind this one, counting each node once and ignoring cycle edges.
        path: ``weight(self)`` plus the largest ``path`` among the open
            direct dependents; equals the chain depth with unit weights.
        on_critical_path: Lies on a longest chain. Chains start at nodes
            with no open blocker inside the set and must have at least two
            nodes.
        in_cycle: Part of a dependency cycle (including a self-loop). Cycle
            edges are ignored for ``blocks_count``, ``path`` and the
            critical path.
    """

    key: K
    blocked: bool
    blocks_count: int
    path: float
    on_critical_path: bool
    in_cycle: bool


def rank_work(
    nodes: Sequence[K],
    edges: Iterable[tuple[K, K]],
    is_open: Callable[[K], bool],
    weight: Weight[K] = unit_weight,
    extra_blocked: Collection[K] = (),
) -> list[WorkRank[K]]:
    """Rank the open nodes by work order.

    Args:
        nodes: The node set in its natural (epic) order, the final
            tie-breaker. Duplicates are dropped; the first position wins.
        edges: ``(blocker, blocked)`` pairs. A blocker may lie outside
            ``nodes``; it then only makes its node ``blocked``. Edges whose
            blocked end is not an open node in ``nodes`` are ignored.
        is_open: Whether a node is open. Called only for nodes in ``nodes``
            and for blockers of open nodes in ``nodes``. Closed nodes and
            closed blockers hold nothing.
        weight: Cost of one node, used for ``path``.
        extra_blocked: Nodes known to be blocked for reasons outside
            ``edges``.

    Returns:
        One ``WorkRank`` per open node, sorted by
        ``(blocked, -blocks_count, -path, position in nodes)``.
    """
    return _analyse(nodes, edges, is_open, weight, extra_blocked)[0]


def critical_chain(
    nodes: Sequence[K],
    edges: Iterable[tuple[K, K]],
    is_open: Callable[[K], bool],
    weight: Weight[K] = unit_weight,
) -> list[K]:
    """Return the first longest chain, from root to tail.

    Arguments as for ``rank_work``. Among equally long chains the one
    whose nodes come first in ``nodes`` wins. Returns ``[]`` when the
    longest chain has fewer than two nodes.
    """
    return _analyse(nodes, edges, is_open, weight, ())[1]


def _reach(adj: Mapping[K, list[K]], start: K) -> set[K]:
    """Return the nodes reachable from ``start`` via at least one edge."""
    seen: set[K] = set()
    queue = deque(adj.get(start, []))
    while queue:
        node = queue.popleft()
        if node in seen:
            continue
        seen.add(node)
        queue.extend(adj.get(node, []))
    return seen


def _adjacency(
    live: list[K], edges: Iterable[tuple[K, K]], pos: Mapping[K, int]
) -> dict[K, list[K]]:
    """Build the dependents lists of the live nodes.

    Returns:
        Each live node mapped to its dependents, sorted by position.
    """
    adj: dict[K, list[K]] = {k: [] for k in live}
    for blocker, blocked in edges:
        adj[blocker].append(blocked)
    for dependents in adj.values():
        dependents.sort(key=pos.__getitem__)
    return adj


def _paths(
    live: list[K], dag: Mapping[K, list[K]], weight: Weight[K]
) -> dict[K, float]:
    """Compute ``path`` over the DAG, dependents before blockers.

    Iterative (topological order), so long chains cannot exhaust the
    recursion limit.

    Returns:
        Each live node mapped to its ``path``.
    """
    indegree = dict.fromkeys(live, 0)
    for dependents in dag.values():
        for d in dependents:
            indegree[d] += 1
    topo: list[K] = []
    queue = deque(k for k in live if indegree[k] == 0)
    while queue:
        node = queue.popleft()
        topo.append(node)
        for d in dag[node]:
            indegree[d] -= 1
            if indegree[d] == 0:
                queue.append(d)
    path: dict[K, float] = {}
    for node in reversed(topo):
        path[node] = weight(node) + max((path[d] for d in dag[node]), default=0.0)
    return path


def _analyse(
    nodes: Sequence[K],
    edges: Iterable[tuple[K, K]],
    is_open: Callable[[K], bool],
    weight: Weight[K],
    extra_blocked: Collection[K],
) -> tuple[list[WorkRank[K]], list[K]]:
    """Rank the open nodes and find the first critical chain.

    Returns:
        The sorted ranks and the first critical chain (``[]`` below two
        nodes).
    """
    order = list(dict.fromkeys(nodes))
    pos = {k: i for i, k in enumerate(order)}
    live = [k for k in order if is_open(k)]
    live_set = set(live)

    open_edges = [
        (a, b) for a, b in dict.fromkeys(edges) if b in live_set and is_open(a)
    ]
    blocked = {b for _, b in open_edges} | (set(extra_blocked) & live_set)

    inner = [(a, b) for a, b in open_edges if a in live_set]
    inner_adj = _adjacency(live, inner, pos)
    reach_all = {k: _reach(inner_adj, k) for k in live}
    cycle = {(a, b) for a, b in inner if a == b or a in reach_all[b]}
    in_cycle = {a for a, _ in cycle}

    dag_edges = [e for e in inner if e not in cycle]
    dag = _adjacency(live, dag_edges, pos)
    path = _paths(live, dag, weight)
    blocks = {k: len(_reach(dag, k)) for k in live}

    def nxt(k: K) -> list[K]:
        if not dag[k]:
            return []
        best = max(path[d] for d in dag[k])
        return [d for d in dag[k] if path[d] == best]

    has_dag_blocker = {b for _, b in dag_edges}
    roots = [k for k in live if k not in has_dag_blocker]
    top = max((path[r] for r in roots), default=0.0)
    starts = [r for r in roots if path[r] == top and dag[r]]

    critical: set[K] = set()
    stack = list(starts)
    while stack:
        node = stack.pop()
        if node in critical:
            continue
        critical.add(node)
        stack.extend(nxt(node))

    chain: list[K] = []
    if starts:
        node = starts[0]
        while True:
            chain.append(node)
            following = nxt(node)
            if not following:
                break
            node = following[0]

    ranks = [
        WorkRank(
            key=k,
            blocked=k in blocked,
            blocks_count=blocks[k],
            path=path[k],
            on_critical_path=k in critical,
            in_cycle=k in in_cycle,
        )
        for k in live
    ]
    ranks.sort(key=lambda r: (r.blocked, -r.blocks_count, -r.path, pos[r.key]))
    return ranks, chain
