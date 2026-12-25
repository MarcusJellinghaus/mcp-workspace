# Step 2 — Re-read blocked issues only when the search disagrees or the stamp expired

## LLM prompt

Read `pr_info/steps/summary.md` (section "The rule"), then implement this step
(`pr_info/steps/step_2.md`) only; step 1 is done (`search_blocked_numbers` returns
`BlockedSearch`). Test first: write/update the tests below, see them fail, then change
the code. Keep all new logic in `cache_dependencies.py`; in `cache.py` change only
step 5b2, its comment and the module docstring. One commit for the step.

## WHERE

- `src/mcp_workspace/constants.py`
- `src/mcp_workspace/github_operations/issues/cache_dependencies.py`
- `src/mcp_workspace/github_operations/issues/cache.py`
- `docs/release-notes.md`
- Tests: `tests/test_constants.py`,
  `tests/github_operations/issues/test_cache_dependencies.py`,
  `tests/github_operations/issues/test_cache_newly_blocked.py`,
  `tests/github_operations/issues/test_cache_links_sub_issues.py`

## WHAT

```python
# constants.py, below DUPLICATE_PROTECTION_SECONDS, with a one-line comment:
# a cached blocked issue the is:blocked search still lists is re-read after this age.
BLOCKED_REREAD_MAX_AGE_MINUTES: int = 15

# cache_dependencies.py
def _expired(cache_data: CacheData, key: str, now: datetime) -> bool:
    """True when the key's cached_at is missing, unparseable or older than the limit."""

def reread_blocked_issues(
    issue_manager: "IssueManager",
    repo_identifier: RepoIdentifier,
    cache_data: CacheData,
    skip_keys: set[str],
    now: datetime,
) -> set[str]:
    """Re-read cached issues whose blocked state may have changed; in place."""
```

Delete `reread_newly_blocked_issues`.

## HOW

- `cache_dependencies.py` imports `timedelta`, `BLOCKED_REREAD_MAX_AGE_MINUTES` from
  `mcp_workspace.constants`, and `parse_iso_timestamp` from
  `mcp_workspace.utils.timezone_utils`.
- `cache.py`: import only `reread_blocked_issues`. Step 5b2 becomes:

```python
blocked_keys: set[str] = set()
if not was_full_refresh:
    blocked_keys = reread_blocked_issues(
        issue_manager, repo_identifier, cache_data, set(fresh_dict) | fetched_keys, now
    )
```

  `reread_keys` drops `newly_blocked_keys`. Rewrite the step 5b2 comment (search first,
  re-read only on disagreement or expired stamp) and the module docstring sentence about
  `cache_dependencies`.
- `search_blocked_numbers` failure warning: replace "skipping the newly-blocked re-read"
  with a text saying only the age limit applies; keep the substrings `search failed` and
  `search rate limit`. The not-complete warning from step 1 says the same.
- `cache_dependencies.py` module docstring: describe the new rule (the table in the
  summary in prose), what "not complete" means, and the accepted staleness trade-off
  (blocker changes on a still-blocked issue show up after the age limit).
- `docs/release-notes.md`: a new section at the top, in the style of the existing ones
  (short bullets, outcome first), headed
  `## Next minor release — issue cache: re-read blocked issues only on change (#522)`:
  - An incremental refresh runs the `is:blocked` search first and re-reads a cached
    issue only when the search and the cache disagree (blocked ↔ not blocked), or when
    a blocked issue's `cached_at` is older than 15 min (`BLOCKED_REREAD_MAX_AGE_MINUTES`).
    Unchanged blocked issues cost no single-issue read and no parent sub-issue re-list.
  - A failed, truncated (>100) or incomplete search applies only the age limit to
    cached blocked issues it doesn't list.
  - `blocked_by_open` and the blocker list of an issue that stays blocked (a blocker
    added or closed among several) can be up to 15 min stale; an unblocked issue is
    noticed at the latest after 15 min plus one poll interval.
  - Library API: `search_blocked_numbers` returns `BlockedSearch(numbers, complete)`;
    `reread_blocked_issues` takes `repo_identifier` and replaces
    `reread_newly_blocked_issues`.
  - No cache version bump.

## ALGORITHM

```
search = search_blocked_numbers(issue_manager, repo_identifier)
listed = {str(n) for n in search.numbers}
keys = []
for key, issue in cache_data["issues"].items():
    if key in skip_keys: continue
    if issue open and (blocked_by_open or 0) > 0:
        if _expired(...) or (search.complete and key not in listed): keys.append(key)
    elif key in listed: keys.append(key)
return _reread_keys(issue_manager, cache_data, keys, now)
```

`_expired`: no stamp → True; `parse_iso_timestamp` raises `ValueError` → True; else
`now - stamp > timedelta(minutes=BLOCKED_REREAD_MAX_AGE_MINUTES)`.

## DATA

Returns the set of keys whose re-read issue was stored (from `_reread_keys`, unchanged).

## TESTS

- `tests/test_constants.py`: `BLOCKED_REREAD_MAX_AGE_MINUTES == 15`.
- `test_cache_dependencies.py`:
  - Import update; existing `TestRereadThroughCache` stays (default stub is complete and
    empty, seeds use `_OLD_STAMP`, 60 min old → behaviour unchanged).
  - `TestRereadBlockedIssues` failure tests call
    `reread_blocked_issues(manager, _REPO, cache_data, ..., _NOW)`.
  - New parametrized rule test, calling `reread_blocked_issues` directly with the search
    monkeypatched; one cached issue #5; each row → `get_issue` called or not. Young stamp
    = 5 min before `_NOW`, at-limit = exactly 15 min, expired = `_OLD_STAMP`:

    | id | cached | stamp | search | read |
    |---|---|---|---|---|
    | unchanged | blocked | young | `([5], True)` | no |
    | at-limit | blocked | 15 min | `([5], True)` | no |
    | age-limit | blocked | expired | `([5], True)` | yes |
    | unblocked | blocked | young | `([], True)` | yes |
    | newly-blocked | not blocked | young | `([5], True)` | yes |
    | newly-blocked-incomplete | not blocked | young | `([5], False)` | yes |
    | not-blocked | not blocked | young | `([], True)` | no |
    | failed-young | blocked | young | `([], False)` | no |
    | failed-expired | blocked | expired | `([], False)` | yes |
    | truncated-or-incomplete-young | blocked | young | `([9], False)` | no |
    | truncated-or-incomplete-expired | blocked | expired | `([9], False)` | yes |
    | missing-stamp | blocked | none | `([5], True)` | yes |
    | unparseable-stamp | blocked | `"garbage"` | `([5], True)` | yes |
    | closed | closed, `blocked_by_open=1` | young | `([], True)` | no |

    (Truncated and incomplete differ only inside `search_blocked_numbers`, tested in
    step 1; both reach this function as `complete=False`.) The
    `newly-blocked-incomplete` row pins that a number the search does list is
    trusted whatever `complete` says: a cached unblocked issue on a failed,
    truncated or incomplete page is still re-read, as today. An implementation
    that checks `complete` before the newly-blocked branch fails this row.
  - Skip keys: a newly-blocked issue in `skip_keys` is not read.
- `test_cache_newly_blocked.py`: remove `TestRereadNewlyBlockedIssues` and the
  `reread_newly_blocked_issues` import. In `test_issue_reread_as_blocked_not_read_twice`
  update the docstring: #7 is cached as blocked past the age limit and the search lists
  it → read exactly once.
- `test_cache_links_sub_issues.py`: new test "two refreshes in a row" (helpers from
  `_sub_issue_cache_helpers`): seed parent #1 with counts matching its two children,
  `_issue(1, sub_total=2, sub_completed=0, **_sub_listed(2, 0, [_ref_data(2),
  _ref_data(3)]))` (`_listed_parent` fixes `sub_total=1`), and children #2, #3
  with `parent=_parent(1)`, `blocked_open=1, blocked_total=1` and matching
  `blocked_by` / `blocked_by_listed`, stamps `_OLD_STAMP`; search stub
  `BlockedSearch([2, 3], True)`; `_reads` returns the same children;
  `manager.list_sub_issue_refs.return_value = [_ref(2), _ref(3)]` for the run-1
  re-list of #1.
  - Run 1 at `_NOW`: `get_issue` called for 2 and 3; `list_sub_issue_refs` called once
    for #1; both children stamped `_NOW_STR`.
  - `reset_mock()`, run 2 with `seed=None` at `_LATER` (5 min later): `get_issue` and
    `list_sub_issue_refs` not called. This also covers "N unchanged blocked issues,
    younger than the age limit, cause no single-issue read".
- Slow / integration tests: none.
