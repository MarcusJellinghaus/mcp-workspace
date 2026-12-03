# Step 9 — Advanced-search transport and `github_search` wiring

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_9.md`).
> Implement step 9 only, test first. Step 8 is done (`SearchSpec.needs_advanced_search` exists).
> Run pylint, pytest (`-n auto`), mypy, lint-imports and `check_file_size(max_lines=750)`; all must pass.
> Produce exactly one commit.

## WHERE

- `src/mcp_workspace/github_operations/search.py` — transport (PyGithub is allowed in `github_operations`).
- `src/mcp_workspace/toolset/github_read.py` — `github_search` wiring + docstring.
- Tests: extend `tests/github_operations/test_search_advanced.py`; tool tests in `tests/github_operations/test_github_read_tools_dependencies.py`.

## WHAT

```python
def search_issues_advanced(client: Github, query: str, sort: str | None,
                           order: str | None) -> PaginatedList[IssueSearchResult]: ...
```

## HOW

- Imports in `search.py`: `from github import Github` (type only, under `TYPE_CHECKING` is fine), `from github.Issue import IssueSearchResult`, `from github.PaginatedList import PaginatedList`.
- `github_search`: `spec = SearchSpec.from_arguments(query, state, labels, assignee, sort, order)`; build `q = spec.to_query(repo.full_name)`; if `spec.needs_advanced_search` → `results = search_issues_advanced(manager._github_client, q, sort, order)`, else the existing `search_issues(**kwargs)` path unchanged. Slicing, `_rawData` PR check and `totalCount` logic stay as they are.
- Import `search_issues_advanced` in the tool's lazy-import block, from the module, so tests patch `mcp_workspace.github_operations.search.search_issues_advanced`.
- Docstring: `is:blocked`, `is:blocking`, `blocked-by:` and `blocking:` (negated too) reflect native dependency links; the tool sends them with GitHub's advanced search and wraps the query in parentheses there, so `OR` stays inside the repo scope.

## ALGORITHM

```
params = {"q": query, "advanced_search": "true"}
if sort: params["sort"] = sort
if order: params["order"] = order
return PaginatedList(IssueSearchResult, client.requester, "/search/issues", params)
```

## DATA

`PaginatedList[IssueSearchResult]` — same type `search_issues` returns.

## Tests

- Transport: mock requester returning `({}, {"total_count": 1, "items": [payload]})`; iterating sends one GET to `/search/issues` with `q`, `advanced_search="true"`, sort and order; `totalCount == 1`.
- Tool: `is:blocked` query → `search_issues_advanced` called with the wrapped query; `search_issues` not called.
- Tool: plain query → `search_issues` called as before; transport not called.
- Tool: `is:blocked` with `sort="bogus"` → error string, no request.
