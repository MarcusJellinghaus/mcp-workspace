# Step 7 — `github_subissue_list` blocked markers

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_7.md`).
> Implement step 7 only, test first. Steps 1–6 are done.
> Run pylint, pytest (`-n auto`), mypy, lint-imports and `check_file_size(max_lines=750)`; all must pass.
> Produce exactly one commit.

## WHERE

- `src/mcp_workspace/toolset/_github_common.py` — `blocked_markers`.
- `src/mcp_workspace/toolset/github_read.py` — row assembly + docstring.
- Tests: extend `tests/github_operations/test_github_read_tools_dependencies.py`.
- `list_sub_issues` and `sub_issues_mixin.py` do **not** change.

## WHAT

```python
def blocked_markers(manager: "IssueManager", children: list[Any]) -> list[str]:
    """One marker per child ("" for none), same order as children."""
```

## HOW

- Lazy imports: `dependency_summary` from `github_operations.issues.types`, `repo_full_name_from_api_url` from `github_operations.base_manager`, `format_blocked_marker` from `github_operations.formatters`.
- Base repo = `repo_full_name(manager)`, called only when some child needs a lookup.
- The child's repo comes from `child.repository_url` (cross-repo child → its own blockers); never read `.repository`.
- Each lookup goes through `dependency_refs` (its own `try`; non-rate-limit errors → `None`).
- Row: `f"#{c.number}  {c.state}  {marker + '  ' if marker else ''}{prefix}{c.title}"`.
- Docstring: describe the marker, `[blocked by N open]` fallback, open children only, one extra request per blocked child.

## ALGORITHM

```
markers, stopped, base = [], False, None
for c in children:
    n = dependency_summary(c).blocked_by_open or 0
    if c.state != "open" or n == 0: markers.append(""); continue
    base = base or repo_full_name(manager) or manager.repo_identifier.full_name   # str; None falls back to the configured repo
    refs = None
    if not stopped:
        try: refs = dependency_refs(manager, repo_full_name_from_api_url(c.repository_url), c.number, "blocked_by")
        except Exception: stopped = True                # rate limit: stop further lookups
    markers.append(format_blocked_marker(n, refs, base))
```

## DATA

`list[str]`, aligned with `children`.

## Tests (children as `MagicMock` with `_rawData` dicts, or real `SubIssue` objects)

- Child without summary / `blocked_by: 0` → no marker, no lookup.
- Open child with open blocker → `#12  open  [blocked by #3]  Title`.
- Closed blocker in the list (summary still lagging) → filtered; fallback `[blocked by 1 open]`.
- Cross-repo child: lookup uses the child's repo; cross-repo blocker rendered `owner/repo#5`.
- Several blockers comma-separated; partly readable → `(+K not readable)`.
- Closed child with `blocked_by > 0` → no marker, no lookup.
- Lookup error on one child → that row falls back to the count, the list still renders.
- Rate limit on the first child → later blocked children fall back to counts without lookups.
- Untrusted child: marker before `[untrusted @x]`.
