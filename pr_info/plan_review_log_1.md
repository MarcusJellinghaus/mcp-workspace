# review-plan review log 1

## Round 1 — 2026-12-12

**Findings**:

pr_info/steps/step_1.md:70 — low — Critical-path `starts` are "path == top and has a DAG dependent", not DAG roots. With a zero or negative `weight`, which the pluggable-weight design allows, a node that has an open inside blocker can start the chain. That contradicts the issue's "Critical-path roots" decision, so `critical_chain` would begin mid-chain. Fix: require that no DAG blocker has `path == top`, or start only from roots.
pr_info/steps/step_1.md:81 — medium — No test case for two equal longest chains. The issue's decision ("all longest chains are marked; the summary line shows the first by epic order") is the trickiest part of the `nxt`/`starts` logic and goes untested. Add a case with two equal chains: both are marked critical, and `critical_chain` returns the one that comes first in epic order.
pr_info/steps/step_3.md:42 — low — Pseudocode operator precedence is wrong. `blocked_by_open or 0 if child.state == "open" else 0` parses as `x or (0 if … else 0)`, so closed children would get a non-zero `open_count` and trigger lookups. That contradicts line 17 ("0 for closed children"). Write it as `(… or 0) if open else 0`.
pr_info/steps/step_4.md:45 — low — `_work_order.py` lists `dependency_summary` among its lazy imports, but nothing in the step-4 algorithm uses it: `open_count` comes from `BlockerLookup`. The unused import would fail ruff F401. Drop it from the list.

**Decisions**:

tasks

- pr_info/steps/step_1.md:70 — Change the critical-path start rule so a chain can only start at a DAG root: a start node must have path == top AND no open DAG blocker whose path == top (or simply: start only from nodes with no inside DAG blockers). This keeps chains from starting mid-chain when weights are zero or negative. Update the pseudocode and the prose to match the issue's 'Critical-path roots' decision.
- pr_info/steps/step_1.md:81 — Add a test case with two equal-length longest chains. Assert that the nodes of both chains are marked critical, and that `critical_chain` returns the chain that comes first in epic order.
- pr_info/steps/step_3.md:42 — Fix the operator precedence in the pseudocode: write `(blocked_by_open or 0) if child.state == "open" else 0` so closed children get open_count 0, matching line 17.
- pr_info/steps/step_4.md:45 — Remove `dependency_summary` from the lazy imports listed for `_work_order.py`, because the step-4 algorithm doesn't use it (open_count comes from `BlockerLookup`).

**Changes**:

applied
applied
applied
applied
applied

## Round 2 — 2026-12-12

**Findings**:

`pr_info/steps/step_4.md:74` — low — No tool test covers the lowercased `IssueKey` matching from `summary.md:42`. If the case of a child's `repository_url` and a blocker's `DependencyRef.repo_full_name` differ and one side misses `.lower()`, the inside edge is silently dropped and the ranking is wrong. Add a test where a sibling blocker's ref uses different repo casing (e.g. `Owner/Repo`) and assert that `[blocks N]` and `critical path:` still appear.

**Decisions**:

tasks

- pr_info/steps/step_4.md:74 — Add a tool test in which a sibling blocker's `DependencyRef.repo_full_name` is cased differently from the child's `repository_url` (e.g. `Owner/Repo` against `owner/repo`). Assert that the inside edge is still matched through the lowercased `IssueKey`: `[blocks N]` and the `critical path:` line must both still appear in the output.

**Changes**:

applied
applied

## Round 3 — 2026-12-12

**Findings**:

`pr_info/steps/step_1.md:72` — medium — The issue defines a critical-path root as a node with "no open blocker inside the set". The plan instead uses "no DAG blocker" (blockers counted after cycle edges are dropped; also `summary.md:33`), and cites the issue's decision as its source. With `a↔b, b→c`, the issue's rule gives no roots and no critical path. The plan's rule starts a chain at the cycle node `b` and marks `b→c` critical. The cycle test at `step_1.md:94` doesn't fix the expected `on_critical_path` values, so either rule passes it. Pick one rule and assert it in that test.

**Decisions**:

dismiss

**Changes**:

dismiss
