# Step 4: `github_subissue_list(order="work")`: graph build, ranking and rendering

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_4.md`. Use TDD: write `tests/github_operations/test_github_read_tools_work_order.py` first, then `src/mcp_workspace/toolset/_work_order.py`, then the `order` parameter in `github_read.py`. Then update the schema snapshot and the README. `order="epic"` output must stay byte-identical. Finish with all project checks passing and one commit.

## WHERE

- New: `src/mcp_workspace/toolset/_work_order.py`
- New: `tests/github_operations/test_github_read_tools_work_order.py`
- Modified: `src/mcp_workspace/toolset/github_read.py` (`github_subissue_list` only)
- Modified: `tests/toolset/tool_schemas/github_subissue_list.json`
- Modified: `README.md`. The trust bullet at about line 139 gets the work-order row format; the `github_subissue_list` table row at about line 373 mentions `order="work"`.

## WHAT

```python
# toolset/_work_order.py
IssueKey = tuple[str, int]                      # (lowercased "owner/repo", number)
WORK_ORDER_FETCH = 100                          # children fetched in work mode

def work_order_rows(
    manager: "IssueManager",
    children: list[Any],                         # as returned by list_sub_issues
    prefixes: list[str],                         # trust prefix per child, same order
    max_results: int,
) -> str: ...

def _child_key(child: Any, base: str) -> IssueKey: ...  # repo from repository_url; base when that read fails
```

```python
# github_read.py: new parameter of github_subissue_list
order: Annotated[
    Literal["epic", "work"],
    Field(description='Row order: "epic" (sub-issue order, default) or "work" '
          "(not blocked first, then most issues waiting behind, longest chain, "
          "epic order; adds [blocks N] [path N] [critical] [cycle] markers and a "
          "critical path line)"),
] = "epic",
```

## HOW

- `_work_order.py` imports `rank_work` and `critical_chain` from `mcp_workspace.workflows.work_order` at module level (pure). It imports `blocker_lookups` and `repo_full_name` from `_github_common`. `repo_full_name_from_api_url`, `format_blocked_marker`, `format_dependency_ref` and `DependencyRef` are imported lazily inside the function, which keeps PyGithub off the startup path (`tests/toolset/test_toolset_imports.py`).
- `github_subissue_list`:
  - fetch with `max_results=WORK_ORDER_FETCH if order == "work" else max_results`;
  - keep the existing guards (`None` → `repo_access_error`, empty → `"No sub-issues."`) and the existing `allowlist_for`;
  - build `prefixes = [untrusted_prefix(login, assoc, trusted) for login, assoc in authors]`;
  - `if order == "work": return work_order_rows(manager, children, prefixes, max_results)`;
  - otherwise the existing join with `prefixes`, byte-identical.
  - Add a docstring paragraph describing work mode. Keep `github_read.py` well under 750 lines.
- Import `Literal` from `typing` in `github_read.py`.

## ALGORITHM

```
lookups, rate_limited = blocker_lookups(manager, children); base = repo_full_name(manager) or manager.repo_identifier.full_name
keys = [_child_key(c, base)]; is_open = {k: c.state == "open"}; edges = []
for c, k, lk with c open and lk.refs: for r in lk.refs: bk = (r.repo_full_name.lower(), r.number); edges.append((bk, k)); is_open.setdefault(bk, r.state == "open")
extra = [k for open c with lk.open_count > 0]; ranks = rank_work(keys, edges, is_open.__getitem__, extra_blocked=extra); chain = critical_chain(keys, edges, is_open.__getitem__)
rows = [open row per rank] + [closed rows in epic order]; lines = rows[:max(0, max_results)]
if chain: lines.append("critical path: " + " → ".join(label[k] for k in chain)); if rate_limited: lines.append("degraded (rate limit)")
```

- **Open row:** markers are `format_blocked_marker(open_count, refs, base)` when `open_count > 0`, then `[blocks N]` and `[path {path:g}]` when `blocks_count > 0`, then `[critical]`, then `[cycle]`. They are joined by `" "`. Row: `f"#{c.number}  open  {markers + '  ' if markers else ''}{prefix}{c.title}"`.
- **Closed row:** `f"#{c.number}  {c.state}  {prefix}{c.title}"`.
- **`label[k]`:** `format_dependency_ref(DependencyRef(<child's original-case repo>, c.number, c.state), base)`.

## DATA

`work_order_rows` returns newline-joined text: rows, then the optional `critical path:` line, then the optional `degraded (rate limit)` line.

## Tests (`tests/github_operations/test_github_read_tools_work_order.py`)

Use the MagicMock style with `@patch("mcp_workspace.github_operations.issues.IssueManager")`, `make_child`, `make_sub_manager` and `rate_limit_error` from `._github_read_tools_helpers`. Set `mock_mgr.list_dependencies.side_effect` per child.

- **Row order and markers:** chain `#1→#2→#3` given in epic order `#3, #2, #1`, plus an unrelated `#4`. Expected:
  ```
  #1  open  [blocks 2] [path 3] [critical]  Title
  #4  open  Title
  #2  open  [blocked by #1] [blocks 1] [path 2] [critical]  Title
  #3  open  [blocked by #2] [critical]  Title
  critical path: #1 → #2 → #3
  ```
  Assert the exact text.
- **Closed child:** listed after the open rows, without markers.
- **External blocker** (`other/proj#9`, open): that child sorts as blocked; the marker shows `other/proj#9`.
- **Repo case:** children `#1` and `#2` with the default `repo_url` (`owner/repo`); `#2`'s blocker ref is `DependencyRef("Owner/Repo", 1, "open")`. The lowercased `IssueKey` still matches the inside edge: `#1` shows `[blocks 1] [path 2] [critical]` and the output ends with `critical path: #1 → #2`.
- **`max_results`:** `max_results=1` gives one row, but the critical-path line still prints; `list_sub_issues` is called with `max_results=100`. Closed rows are cut before open ones.
- **Degraded:** with a rate limit on the first lookup, both blocked children sort as blocked, and the last line is `degraded (rate limit)`.
- **Cycle:** two children blocking each other both get `[cycle]`.
- **Trust prefix:** with `make_child(..., login="x", association="NONE")` and an empty allowlist (monkeypatch `mcp_workspace.config.get_trusted_commenters`), the prefix sits after all markers, directly before the title.
- **`order="epic"`:** with the same blocked children as the first test, the output equals the epic-mode text (`#3  open  [blocked by #2]  Title` …) and `list_sub_issues` is called with `max_results=30`.

## Schema snapshot

Add to `tests/toolset/tool_schemas/github_subissue_list.json` under `properties` (keys sorted, as in the file):

```json
"order": {
  "default": "epic",
  "enum": ["epic", "work"],
  "type": "string"
},
```

Match the exact layout the snapshot test reports. If the generated schema differs (e.g. uses `const`/`anyOf`), copy the generated form.

## README

- Trust bullet: append that with `order="work"`, open rows read `#N  open  [blocked by #3] [blocks 2] [path 3] [critical]  [untrusted @login] Title`.
- Table row: "Lists an issue's sub-issues; marks open sub-issues that have open blockers; `order="work"` ranks open sub-issues by work order (blocks, chain length, critical path)".
