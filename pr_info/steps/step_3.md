# Step 3: Open-PR list

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_3.md`. Steps 1 and 2
> are done. Implement this step only, test first. Finish with the project's
> checks passing and one commit's worth of changes.

## WHERE

- `caching/etag.py`
- `caching/_pr_fetch.py`
- `caching/pull_requests.py`
- `tests/github_operations/caching/test_etag.py`, `test_pull_requests_etag.py`

## WHAT

```python
# etag.py
def page_converter(
    requester: Any, content_class: type[Any],
    parse: Callable[[list[Any]], list[Any]], per_page: int,
) -> Convert: ...

# _pr_fetch.py
def _valid_prs(data: Any) -> bool: ...
```

## HOW

- `_snapshot_or_fetch`: call `self._conditional(f"{repo.url}/pulls",
  {"state": "open", "per_page": 100}, valid=_valid_prs,
  convert=page_converter(repo.requester, PullRequest, <_parse_pr per item>, 100))`;
  if `None`, `_fetch_open_prs(repo)`.
- Items are built as `content_class(requester, headers, item)`, as `PaginatedList` does.
- Further pages: `PaginatedList(content_class, requester, next_url)`, which sends
  no `If-None-Match`. `next_url` is the `rel="next"` URL of `headers["link"]`.
- Update the module docstring of `pull_requests.py`.

## ALGORITHM

```
if raw is not a list of dicts with an int "number": return None
items = [content_class(requester, headers, item) for item in raw]
next_url = rel="next" from headers.get("link")
if next_url: items += list(PaginatedList(content_class, requester, next_url))
return parse(items), next_url is None and len(raw) < per_page
```

## DATA

Entry data: `list[OpenPullRequest]`. `_valid_prs`: a list of dicts, each with
every key of `OpenPullRequest.__annotations__` (includes `_LIST_FIELDS`).

## TESTS

- 304 returns the stored PRs and the snapshot gets a new `fetched_at`.
- 200 with a new ETag replaces PRs and entry.
- Empty list: stored, and a 304 gives `[]` without calling `get_pulls`.
- Full first page and next-page link: all PRs returned, no entry, no header on
  page 2.
- Invalid stored PR data and a non-list answer fall back to `get_pulls`.
- `bypass_prs` sends no header.
- Slow or integration tests: none.
