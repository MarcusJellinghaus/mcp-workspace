# Summary: conditional requests (ETag) on the poll calls (#543)

## Goal

The poll requests send the ETag of the last answer. GitHub answers 304 (free) if
nothing changed, and the stored data is used again.

Requests covered: issue list (incremental), open-PR list, newest workflow runs,
in-progress workflow runs, base-branch tip.

## Design

### One helper: `github_operations/caching/etag.py`

```python
conditional_get(requester, token, url, parameters, *, stored, updates, valid, convert) -> data | None
```

- Returns the converted data, from the answer (200) or from the stored entry (304).
- Returns `None` for "use today's call": no string token, a broken entry
  (ETag format or stored data), or an unexpected answer shape, which includes
  an answer that is not a `(headers, data)` pair.
  Rate limits, connection errors and timeouts raise.
- Writes `updates[key] = entry` (keep or replace) or `updates[key] = None`
  (remove). `key` is the exact URL including the query string.
- Callers test `is None`, never truthiness: `[]` is a valid answer.

### One entry shape in both cache files

```
{url: {"etag": str, "token_id": str, "data": <converted data>, "expires_at": str}}
```

| File | Key | `expires_at` | Written |
|---|---|---|---|
| `.prs.json` | top-level `etags` | yes, set on a 200, kept on a 304 | merged per URL |
| issue cache | `list_etag` (one URL) | no | from `metadata` as a whole, with the cursor |

Neither cache version changes. Older installs drop the new keys when they save,
which is safe.

### Architectural changes

- New module `caching/etag.py`. It imports nothing from `pull_requests`, and
  nothing from `issues` at runtime (import cycle).
- New manager method `IssueManager._list_issues_with_etag`. It shares one
  per-issue conversion function with `_list_issues_no_error_handling`.
- The choice between the ETag path and today's call is made outside the manager
  method, so a mock manager without a string token keeps using
  `_list_issues_no_error_handling`.
- PR and issue lists ask for `per_page=100`. Further pages are read with
  PyGithub's `PaginatedList` from the next-page link, without `If-None-Match`.
- Stored data is the converted form (parsed PRs, `IssueData`, reduced run
  markers, tip SHA), never the raw answer.

## Rules that hold in every step

- A new header dict per request; never log or store it.
- Never send `If-None-Match` through a `PaginatedList`.
- A 304 is `data is None` after an ETag was sent.
- Only calls that exist in PyGithub 2.10.0.
- Existing tests pass unchanged: mock managers have no string token, and a real
  manager with a string token over a mock repository gets an answer that is not
  a `(headers, data)` pair, so it falls back to today's call.
- `issues/cache.py` has 738 of 750 lines: add only the calls there.

## Steps

1. Helper, `.prs.json` ETag section, base tips
2. Run markers
3. Open-PR list
4. Issue list
5. Docs

## Files

Created:

- `src/mcp_workspace/github_operations/caching/etag.py`
- `tests/github_operations/caching/test_etag.py`
- `tests/github_operations/caching/test_pull_requests_etag.py`
- `tests/github_operations/issues/test_cache_list_etag.py`

Modified:

- `src/mcp_workspace/github_operations/caching/pull_requests.py`
- `src/mcp_workspace/github_operations/caching/_pr_fetch.py`
- `src/mcp_workspace/github_operations/issues/manager.py`
- `src/mcp_workspace/github_operations/issues/cache.py`
- `src/mcp_workspace/github_operations/issues/_cache_io.py`
- `docs/github-caches.md`, `docs/github-traffic.md`, `docs/release-notes.md`
