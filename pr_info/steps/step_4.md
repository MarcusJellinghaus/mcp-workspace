# Step 4 — Formatter helpers, view lines, list marker

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_4.md`).
> Implement step 4 only, test first. Steps 1–3 are done. Pure formatting — no API calls.
> Run pylint, pytest (`-n auto`), mypy and lint-imports; all must pass. Produce exactly one commit.

## WHERE

- `src/mcp_workspace/github_operations/formatters.py`
- Tests: new `tests/github_operations/test_formatters_dependencies.py`.

## WHAT

```python
def format_dependency_ref(ref: DependencyRef, base_repo: str) -> str: ...
def render_refs(refs: list[DependencyRef], base_repo: str, expected: int | None,
                *, with_state: bool) -> str | None: ...
def format_dependency_text(refs: list[DependencyRef] | None, total: int, base_repo: str,
                           *, skipped: bool = False) -> str: ...
def format_blocked_marker(open_count: int, refs: list[DependencyRef] | None, base_repo: str) -> str: ...

def format_issue_view(..., body_note=None, blocked_by: str | None = None,
                      blocking: str | None = None) -> str: ...
def format_issue_list(issues, max_results=30, repo_full_name=None, *, trusted,
                      blocked: bool | None = None) -> str: ...
```

## HOW

- Import `DependencyRef` from `mcp_workspace.github_operations.issues.types` (pure module).
- `format_issue_view`: after the `Linked branches` line, `header += f"\nBlocked by: {blocked_by}"` when not None, then the same for `Blocking:`. The untrusted-summary line stays line 4.
- `format_issue_list` row: `#{n} [{state}] {marker}{prefix}{title}{labels}` where
  `marker = f"[blocked by {k} open] "` when `k = issue.get("blocked_by_open") or 0` is above 0.
- Empty result: `"No blocked issues found{where}."` / `"No unblocked issues found{where}."` when `blocked` is set; unchanged otherwise.
- Truncation hint: `"narrow with state/labels/assignee/since/blocked."`

## ALGORITHM

```
format_dependency_ref: "#N" if ref repo equals base_repo (case-insensitive) else "owner/repo#N"
render_refs: None if no refs; join refs (", "), each with " (state)" when with_state;
             k = (expected or 0) - len(refs); append " (+k not readable)" only when k > 0
format_dependency_text: skipped -> f"{total} total"; refs None -> "unknown (lookup failed)";
             else render_refs(refs, base_repo, total, with_state=True) or f"none readable ({total} total)"
format_blocked_marker: open_refs = [r for r in refs or [] if r.state == "open"]
             text = render_refs(open_refs, base_repo, open_count, with_state=False)
             return f"[blocked by {text or f'{open_count} open'}]"
```

## DATA

All return `str` (or `str | None` for `render_refs`).

## Tests

- Ref rendering: same repo (different case) → `#12`; other repo → `owner/repo#7`.
- Text: two refs with states; `none readable (2 total)`; `(+1 not readable)`; K ≤ 0 → no suffix; `unknown (lookup failed)`; skipped → `3 total`.
- Marker: open refs only (closed filtered out); fallback `[blocked by 2 open]` when refs `None` or none open; partial `(+1 not readable)`.
- View: lines appear after `Linked branches`, in order; absent when `None`; untrusted summary stays line 4.
- List: `#12 [open] [blocked by 2 open] [untrusted @x] Title`; no marker for 0 / `None` / missing key; a title containing `[blocked by 2 open]` leaves the marker slot empty and the title intact after the prefix; `blocked` empty texts; hint names `blocked`.
