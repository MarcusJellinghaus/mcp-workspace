# Summary — #488 Work-order ranking for an epic's sub-issues

## Goal

Rank an epic's open sub-issues by work order: first the ones that are not blocked, then the ones with the most issues transitively waiting behind them, then the longest chain, then epic order. The ranking comes in two forms:

- a pure, reusable algorithm (`rank_work`), which mcp_coder's hub uses through a shim;
- an opt-in `order="work"` mode of `github_subissue_list`, which `/epic_run` uses.

The default `order="epic"` output stays byte-identical.

## Architectural / design changes

| Layer | Change |
|---|---|
| `workflows` (pure, tach `depends_on = []`) | New `work_order.py`: generic over the node key `K`. No I/O, no PyGithub. Public API: `rank_work`, `critical_chain`, `WorkRank`, `Weight`, `unit_weight`. |
| `toolset` → `workflows` | New tach edge. Import-linter already allows it. |
| `toolset/_github_common.py` | `blocked_markers` splits into `blocker_lookups` (refs per child plus a rate-limit flag) and a thin `blocked_markers` wrapper. The epic output is unchanged. |
| `toolset/_work_order.py` (new) | Builds the graph from sub-issues plus blocker lookups, ranks it and renders the work-order rows. It does no fetching and handles no trust: `github_subissue_list` passes in the children and the precomputed trust prefixes. |
| `toolset/github_read.py` | `github_subissue_list` gains `order: Literal["epic", "work"] = "epic"`. One fetch, one set of guards and one trust path for both modes. Work mode fetches up to 100 children and branches to `work_order_rows`. |
| `github_operations` | Unchanged. No new PyGithub import outside it. |

### Algorithm decisions (KISS)

- **Deduplication:** `dict.fromkeys` on `nodes` and on `edges`; the first position wins.
- **Open edges:** an edge counts only when its blocked end is an open node in `nodes` and its blocker is open. Edges into outside nodes are ignored.
- **`blocked`:** has an open blocker (inside or outside the set) or is listed in `extra_blocked`. Cycle edges and self-loops count here too.
- **Cycle edges:** `(a, b)` is a cycle edge when `a == b` or `b` reaches `a`. This is exactly "same strongly connected component" from the Decisions table. It is computed from per-node reachability, which `blocks_count` needs anyway, instead of a separate Tarjan pass; the result is identical. Nodes with a cycle edge are marked `in_cycle`.
- **The DAG:** the inside edges between open nodes, minus the cycle edges. All metrics use it.
- **`blocks_count`:** the size of the node's reachable set in the DAG.
- **`path`:** `weight(k) + max(path of DAG dependents, default 0)`, computed by memoised recursion.
- **Critical path, without a forward pass or float tolerance:**
  - Chains start only at DAG roots: nodes with no open blocker inside the set, once cycle edges are dropped. With zero or negative weights, a node in the middle of a chain can match its root's `path`, so a `path` maximum alone is not enough.
  - The starts are the roots whose `path` equals the largest root `path` and that have a dependent. Requiring a dependent is the "≥ 2 nodes" rule.
  - From each node, follow the dependents whose `path` equals the largest dependent `path`. The comparison is exact because the values are the same floats.
  - Every node reached is `on_critical_path`.
  - `critical_chain` walks the first start and, at each step, the first matching dependent by epic order.
- **Sort key:** `(blocked, -blocks_count, -path, epic position)`.

### Tool decisions

- **Keys:** `(repo_full_name.lower(), number)`, so a child's `repository_url` and a blocker's `DependencyRef.repo_full_name` match regardless of case.
- **`is_open`:** the child's state for children. For external blockers, `DependencyRef.state`.
- **`extra_blocked`:** every open child whose summary has `blocked_by_open > 0`. These are exactly the rows with a `[blocked by …]` marker, so a skipped, failed or inconsistent lookup still sorts as blocked.
- **Open row format:** `#N  open  [blocked by …] [blocks N] [path P] [critical] [cycle]  <trust prefix>title`.
  - Markers are joined by single spaces, with two spaces before the trust prefix and title.
  - `[blocks N]` and `[path P]` appear only when `blocks_count > 0`, i.e. the node has dependents.
  - `P` is rendered as `f"{path:g}"`.
- **Row order:** open children in rank order, then closed children as `#N  closed  <prefix>title` in epic order.
- **`max_results`:** applies to the rows only. Closed children are cut first, by taking `rows[:max_results]`.
- **Trailing lines** (always printed when they apply, after the cut):
  - `critical path: #a → #b → …`, with refs from `format_dependency_ref`;
  - `degraded (rate limit)` as the last line.

## Files

### Created
- `src/mcp_workspace/workflows/work_order.py`
- `tests/workflows/test_work_order.py`
- `src/mcp_workspace/toolset/_work_order.py`
- `tests/github_operations/test_blocker_lookups.py`
- `tests/github_operations/test_github_read_tools_work_order.py`

### Modified
- `tach.toml`: add the `mcp_workspace.workflows` edge to `mcp_workspace.toolset`.
- `src/mcp_workspace/toolset/_github_common.py`: add `BlockerLookup` and `blocker_lookups`; `blocked_markers` becomes a wrapper.
- `src/mcp_workspace/toolset/github_read.py`: add the `order` parameter and the branch to `work_order_rows`.
- `tests/github_operations/_github_read_tools_helpers.py`: receives `make_child`, `make_sub_manager` and `rate_limit_error`.
- `tests/github_operations/test_github_read_tools_dependencies.py`: uses the moved helpers.
- `tests/toolset/tool_schemas/github_subissue_list.json`: gains the `order` property.
- `README.md`: the trust row-format bullet and the `github_subissue_list` table row.

## Steps

1. Pure `workflows/work_order.py`, its tests and the tach edge (unblocks mcp_coder#1796).
2. Move the sub-issue test helpers into `_github_read_tools_helpers.py`. Test-only refactor.
3. Split `blocked_markers` into `blocker_lookups` plus a wrapper.
4. `toolset/_work_order.py`, the `order` parameter, tool tests, the schema snapshot and the README (unblocks mcp_coder#1795).
