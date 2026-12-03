# Step 5 — `github_issue_view` dependency lines

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_5.md`).
> Implement step 5 only, test first. Steps 1–4 are done.
> Run pylint, pytest (`-n auto`), mypy, lint-imports and `check_file_size(max_lines=750)`; all must pass.
> If `src/mcp_workspace/toolset/github_read.py` would exceed 750 lines, write one line to `pr_info/.blocked.txt` and stop.
> Produce exactly one commit.

## WHERE

- `src/mcp_workspace/toolset/_github_common.py` — lookup helpers.
- `src/mcp_workspace/toolset/github_read.py` — wiring + docstring.
- Tests: new `tests/github_operations/test_github_read_tools_dependencies.py`.

## WHAT

```python
def dependency_refs(manager: "IssueManager", repo: str, number: int,
                    kind: "DependencyKind") -> list["DependencyRef"] | None:
    """Links of one issue; None on failure. Rate limits are re-raised."""

def dependency_lines(manager: "IssueManager", issue: "IssueData") -> tuple[str | None, str | None]:
    """(blocked_by_text, blocking_text) for the view; None omits the line."""
```

## HOW

- Lazy imports inside the functions (keeps PyGithub off the startup path): formatter helpers from `github_operations.formatters`.
- `dependency_refs`: `try: return manager.list_dependencies(...)`; `except Exception`: re-raise when `_rate_limit_message(exc) is not None` (the existing helper in this module, which also recognises `GitHubRateLimitError`), else `logger.debug(..., exc_info=True)` and return `None`.
- `github_issue_view`: after `get_issue` succeeded, `blocked_by, blocking = dependency_lines(manager, issue)`; pass both to `format_issue_view`.
- Docstring of `github_issue_view`: describe the `Blocked by:` / `Blocking:` lines, ref format, `none readable (N total)`, `(+K not readable)`, `unknown (lookup failed)`, numbers and states only, omitted without links.

## ALGORITHM

```
totals = [("blocked_by", issue.get("blocked_by_total")), ("blocking", issue.get("blocking_total"))]
if no total > 0: return (None, None)                 # no request at all
repo: str = repo_full_name(manager) or manager.repo_identifier.full_name   # narrowed; None falls back to the configured repo
stopped = False ; texts = []
for kind, total in totals:
    if not total: texts.append(None); continue
    if stopped: texts.append(format_dependency_text(None, total, repo, skipped=True)); continue
    try: refs = dependency_refs(manager, repo, issue["number"], kind)
    except Exception: stopped, refs = True, None       # only rate limits arrive here
    texts.append(format_dependency_text(refs, total, repo))
```

## DATA

`(str | None, str | None)`.

## Tests (mock `IssueManager` as the existing view tests do; `make_issue(...)` plus the three keys)

- No links (totals 0 / `None` / missing) → no lines, `list_dependencies` and `_get_repository` not called.
- Open blocker, closed blocker, cross-repo blocker → rendered refs with states.
- PR (`None` totals) → no lines.
- Total 2, list returns 1 → `(+1 not readable)`; list empty → `none readable (2 total)`.
- `list_dependencies` raises `GithubException(404)` → `unknown (lookup failed)`, view still renders.
- First lookup raises a rate-limit `GithubException` (403 with `x-ratelimit-remaining: 0`) → `Blocked by: unknown (lookup failed)`, `Blocking: N total`, second lookup not called.
- Only `blocking_total > 0` → only the `blocking` lookup runs.
