# Step 1: Pure work-order algorithm (`workflows/work_order.py`) and the tach edge

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md`. Use TDD: write `tests/workflows/test_work_order.py` first, then `src/mcp_workspace/workflows/work_order.py`, then add the tach edge. Do not touch the toolset in this step. Finish with all project checks passing and one commit.

## WHERE

- New: `src/mcp_workspace/workflows/work_order.py`
- New: `tests/workflows/test_work_order.py` (`tests/workflows/__init__.py` already exists)
- Modified: `tach.toml`. In the `[[modules]]` block `path = "mcp_workspace.toolset"`, add `{ path = "mcp_workspace.workflows" },` to `depends_on`.

## WHAT

```python
K = TypeVar("K", bound=Hashable)          # Python 3.11: TypeVar + Generic, no PEP 695
Weight = Callable[[K], float]

def unit_weight(_: object) -> float: ...  # returns 1.0

@dataclass(frozen=True)
class WorkRank(Generic[K]):
    key: K
    blocked: bool
    blocks_count: int
    path: float
    on_critical_path: bool
    in_cycle: bool

def rank_work(
    nodes: Sequence[K],
    edges: Iterable[tuple[K, K]],        # (blocker, blocked)
    is_open: Callable[[K], bool],
    weight: Weight[K] = unit_weight,
    extra_blocked: Collection[K] = (),
) -> list[WorkRank[K]]: ...

def critical_chain(
    nodes: Sequence[K],
    edges: Iterable[tuple[K, K]],
    is_open: Callable[[K], bool],
    weight: Weight[K] = unit_weight,
) -> list[K]: ...                         # first longest chain by epic order; [] below 2 nodes

def _analyse(nodes, edges, is_open, weight, extra_blocked) -> tuple[list[WorkRank[K]], list[K]]: ...
def _reach(adj: Mapping[K, list[K]], start: K) -> set[K]: ...   # nodes reachable via >= 1 edge (BFS)
```

The public functions are thin wrappers that return `_analyse(...)[0]` and `_analyse(...)[1]`. Docstrings state the field meanings from the issue's Design section, including that weight policy belongs to the consumer.

## HOW

- Imports: only stdlib (`dataclasses`, `typing`, `collections.abc`). No project imports, because tach `depends_on = []` for `workflows`.
- `is_open` is called only for nodes in `nodes` and for blockers of open nodes in `nodes`.

## ALGORITHM

```
order = list(dict.fromkeys(nodes)); pos = {k: i}; live = [k for k in order if is_open(k)]
open_edges = [(a, b) for a, b in dict.fromkeys(edges) if b in live and is_open(a)]
blocked = {b for _, b in open_edges} | (set(extra_blocked) & live)
inner = [e for e in open_edges if e[0] in live]; reach_all = {k: _reach(adj(inner), k)}
cycle = {(a, b) in inner if a == b or a in reach_all[b]}; in_cycle = {a for a, _ in cycle}
dag = adj(inner - cycle) (dependents sorted by pos); path(k) = weight(k) + max(path(d) for d in dag[k], default=0) (memo); blocks = len(_reach(dag, k))
```

Critical path:

A chain starts only at a DAG root, i.e. a node with no open blocker inside the set once cycle edges are dropped (the issue's "Critical-path roots" decision). `top` is the largest `path` among the roots. With zero or negative weights, a node in the middle of a chain can have a `path` equal to or above its root's, so a chain must never start from a node just because its `path` is the maximum.

```
roots = [k in live if k has no DAG blocker]
top = max(path[r] for r in roots); starts = [r in roots if path[r] == top and dag[r]]
nxt(k) = [d in dag[k] if path[d] == max(path of dag[k])]
critical = everything reached from starts via nxt; chain = walk starts[0], nxt(k)[0], ... until nxt is empty
ranks sorted by (blocked, -blocks_count, -path, pos)
```

## DATA

- `rank_work` returns one `WorkRank` per open node, sorted. Closed nodes are absent.
- `critical_chain` returns the node keys from root to tail, or `[]`.

## Tests (`tests/workflows/test_work_order.py`, table-driven)

Use string keys and `is_open = lambda k: k not in closed`. Parametrize the cases with expected `(key, blocked, blocks_count, path, on_critical_path, in_cycle)` tuples in result order, plus the expected chain:

- chain `a→b→c`: order `a, b, c`; `a` blocks 2, path 3; all on the critical path; chain `[a, b, c]`.
- diamond `a→b, a→c, b→d, c→d`: `a` blocks 3 (`d` counted once), path 3.
- two roots: two independent chains of different length; the longer one ranks first and only it is critical.
- external blocker `x→a` (`x` not in `nodes`, open): `a` is blocked; `x` is not in the result.
- closed blocker `x→a`, `x` closed: `a` is not blocked.
- closed child in `nodes`: absent from the result; its edges hold nothing.
- cycle `a→b, b→a`, plus `b→c`: `a` and `b` are `in_cycle` and blocked; `b` blocks 1 (`c`); no infinite loop.
- self-loop `a→a`: `a` is `in_cycle` and blocked, blocks 0.
- duplicate edges and a duplicate node: same result as without duplicates; the first position wins.
- `extra_blocked=["a"]`: `a` sorts after the unblocked nodes.
- weighted path: `weight={"a": 2.0, "b": 0.5}`, edge `a→b`, giving `path` 2.5 and 0.5.
- tie-break: equal metrics keep the epic order.
- two equal longest chains `c→d` and `a→b`, with order `c, d, a, b`: all four nodes are on the critical path; `critical_chain` returns `[c, d]`, the chain that comes first in epic order.
- zero-weight root: `weight={"a": 0.0}` (others 1.0), chain `a→b→c`: the chain starts at the root, so `critical_chain` is `[a, b, c]`, not `[b, c]`.
- single-node longest chain: no node is critical and the chain is `[]`.
