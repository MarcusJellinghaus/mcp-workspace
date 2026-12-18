# Summary — #504 feat(github): per-severity counts in repo alerts

Part of MarcusJellinghaus/mcp_coder#1918; needed by mcp_coder#1923; follow-up to #502.

## Goal

`get_repo_alerts` keeps only the first 5 items per kind, so a consumer cannot see a
`high` / `critical` alert beyond the newest five. Add `RepoAlertKind.severity_counts`:
the number of alerts per severity over every alert of the first page that
`_read_kind` already fetches. No extra request.

## Architectural / design changes

- **Data shape:** `RepoAlertKind` (TypedDict) gains a required key
  `severity_counts: dict[str, int]`. No new exported names.
- **Single mapping pass:** `_read_kind` maps every alert of the page once with the
  kind's existing item function (`_dependabot_item`, `_secret_item`, `_code_item`).
  `items` = first `_MAX_ITEMS` of that list; `severity_counts` counts the `severity` of
  every mapped item that is a non-empty `str`. Severity therefore comes only from the
  item mapping — no second derivation, and secret-scanning payloads are still read
  through the whitelisted mapper only.
- **Counting rule:** null / missing / empty / non-string severities are skipped (no
  made-up key), so `sum(severity_counts.values()) <= count`. Keys are GitHub's strings
  unnormalised (`"none"` counted as `"none"`). Stored as a plain `dict` (not `Counter`)
  so a fresh result equals the reloaded JSON.
- **Unavailable kinds:** `_unavailable()` returns `severity_counts == {}`; this covers
  403/404 kinds and the "repository not accessible" result.
- **Cache:** `REPO_ALERTS_CACHE_VERSION` 1 → 2. `load_json(path, expected_version)`
  already treats a version mismatch as a miss, so old entries are refetched. `_valid()`
  is unchanged.
- **Unchanged:** `items` order (GitHub's, newest first), `count`, `truncated`, item
  mappers, `_valid()`, request parameters.

## Files modified

| File | Change |
|---|---|
| `src/mcp_workspace/github_operations/caching/repo_alerts.py` | version 2, new TypedDict key, counting in `_read_kind`, `{}` in `_unavailable` |
| `tests/github_operations/caching/test_repo_alerts.py` | fixture updates, extended tests, 3 new tests |
| `docs/release-notes.md` | new `#504` section |

No files or modules are created.

## Steps

1. [step_1.md](step_1.md) — severity counts, cache version 2, tests, release note (one commit).
