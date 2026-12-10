# Summary — #481 PullRequestCache: public open-PR list with title, URL, assignees and requested reviewers

Part of MarcusJellinghaus/mcp_coder#1719; unblocks mcp_coder#1726 (hub lists open PRs without an issue).

## Goal

1. `OpenPullRequest` gains `title`, `html_url`, `assignees`, `requested_reviewers`, parsed from the open-PR list payload without any per-PR request.
2. `PullRequestCache.open_prs()` exposes the snapshot's PR list.
3. Old cache files keep working: no `PRS_CACHE_VERSION` bump.

## Architectural / design changes

All changes are in one module, `src/mcp_workspace/github_operations/caching/pull_requests.py`. No new modules, no new dependencies, no cache-format version change.

| Area | Change | Design reason |
|---|---|---|
| `OpenPullRequest` (TypedDict) | Four new keys, all `NotRequired`: `title: str`, `html_url: str`, `assignees: list[str]`, `requested_reviewers: list[str]` (user logins; team requests are out of scope) | Required keys would break `OpenPullRequest` dict literals in mcp_coder tests (mypy). An old-shaped snapshot can still be merged in, so consumers read the keys with `.get()` defaults. |
| `_parse_pr` | Reads the four list-item properties. `title` / `html_url`: `getattr(pr, name, None) or ""`. Lists: new helper `_logins(pr, name)`, which catches `BadAttributeException` for each list on its own. Never `pr.raw_data`. | Tolerates a missing attribute on a non-PyGithub item (mcp_coder passes a `SimpleNamespace`) and `null` values on a real `PullRequest`. A `null` `assignees` must not stop `requested_reviewers` from being parsed. `raw_data` would complete the object (one GET per PR). |
| Snapshot reuse guard | New constant `_LIST_FIELDS`; `_snapshot_or_fetch` reuses a loaded snapshot only if it is younger than 60 s **and** every PR has all `_LIST_FIELDS` keys (key presence, not truthiness). Otherwise the list is fetched again. | Replaces a version bump: at most one extra list fetch, and stored results survive. With a bump, old and new installs on one machine would wipe each other's slots on every save. The guard is **not** in `_valid_snapshot`, because `save()` uses that function too, and rejecting the disk snapshot there could skip a save. |
| Public accessor | `PullRequestCache.open_prs() -> list[OpenPullRequest]`, wrapped in `_guarded` like `find_pr`, via a private `_open_prs`. Returns a new list of the live snapshot dicts (read-only by contract), in API order. | Same fetch rules as `find_pr` (60 s duplicate protection; a non-empty `bypass_prs` forces a fetch, #478) and the same rate-limit handling. No copy cost per call. |
| Docs | Module docstring, README "GitHub caches", `docs/release-notes.md` | Describe the new fields, the reuse guard, and `open_prs()`. |

Unchanged: `find_pr`, `base_tip`, the slot methods, `save()`, `_merged_snapshot`, `_valid_snapshot`, `PRS_CACHE_VERSION`. Request counts in the existing steady-state tests stay the same.

## Files

Modified:

- `src/mcp_workspace/github_operations/caching/pull_requests.py` — TypedDict keys, `_logins`, `_parse_pr`, `_LIST_FIELDS`, reuse guard, `open_prs()` / `_open_prs`, module docstring.
- `tests/github_operations/caching/test_pull_requests_snapshot.py` — `_mock_pr` and `_open_pr` get the four fields; new parser, reuse-guard, merge and `open_prs()` tests.
- `tests/github_operations/caching/_pr_cache_test_helpers.py` — `_pr_list_item` gets the four attributes. That file's `_open_pr` stays unchanged.
- `README.md` — section "GitHub caches".
- `docs/release-notes.md` — new top section for #481.

Created: none (besides these plan files).

## Steps

1. [step_1.md](./step_1.md) — New list fields in `OpenPullRequest`, parsing, snapshot reuse guard, docs for both.
2. [step_2.md](./step_2.md) — Public `open_prs()` accessor, its tests and docs.

Each step is one commit: tests, implementation, docs, and all checks passing.
