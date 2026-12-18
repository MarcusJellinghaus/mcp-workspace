# Step 1 — Per-severity counts in repo alerts, cache version 2

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement this step (`pr_info/steps/step_1.md`)
> for issue #504. Follow TDD: update and add the tests first, then change
> `repo_alerts.py`, then add the release note. Keep the change minimal (KISS): no new
> helper functions, no changes to the item mappers or `_valid()`. Run the project's
> required checks; this step is one commit.

## WHERE

- `src/mcp_workspace/github_operations/caching/repo_alerts.py`
- `tests/github_operations/caching/test_repo_alerts.py`
- `docs/release-notes.md`

## Tests first (`test_repo_alerts.py`)

Fixture helpers:
- `_kind(count=0)` → also `"severity_counts": {}`.
- `_write_entry(expired=False, alerts=None, version=REPO_ALERTS_CACHE_VERSION)` → writes
  `"version": version`.

Existing tests extended:
- `test_forbidden_or_missing_kind_is_unavailable`: expected dict gains
  `"severity_counts": {}`.
- `test_secret_scanning_never_keeps_secret`: assert
  `result["secret_scanning"]["severity_counts"] == {}`.
- `test_repository_not_accessible`: in the existing loop assert
  `result[kind]["severity_counts"] == {}`.
- `test_code_scanning_severity`: parametrize `("security", "severity", "expected")` with
  `("critical", "warning", "critical")`, `(None, "warning", "warning")`,
  `(None, "none", "none")`; call `_code_alert(security, severity)`; also assert
  `kind["severity_counts"] == {expected: 1}`.

New tests:
- `TestKinds.test_severity_counts_cover_whole_page`: 8 Dependabot alerts, the 6th
  (`n == 6` of 1..8) `"high"`, the rest `"low"`. Assert `len(items) == 5`,
  `severity_counts == {"low": 7, "high": 1}`, `type(severity_counts) is dict`,
  `_read()["alerts"] == result`.
- `TestKinds.test_missing_or_invalid_severity_not_counted`: one Dependabot page with
  severities `None`, `""`, `3` (via `_dependabot_alert(n, severity)`; widen its
  `severity` annotation to `Any`) and `{"number": 4}` (no advisory). Assert
  `count == 4`, `severity_counts == {}`.
- `TestCache.test_version_1_entry_fetched_again`: `_write_entry(version=1)` (unexpired),
  manager with one Dependabot alert → `count == 1`,
  `manager._get_repository.assert_called_once_with()`,
  `_read()["version"] == REPO_ALERTS_CACHE_VERSION`.

## WHAT / HOW (`repo_alerts.py`)

- `REPO_ALERTS_CACHE_VERSION = 2`
- `from collections import Counter`
- `RepoAlertKind` gains
  `severity_counts: dict[str, int]  # per severity over the whole first page; non-empty str severities only`
- `_unavailable(reason: str) -> RepoAlertKind` adds `"severity_counts": {}`.
- `_read_kind(repo, path, params, to_item) -> RepoAlertKind`: signature unchanged; the
  success branch maps all alerts once.

## ALGORITHM (`_read_kind` success branch)

```
alerts = [a for a in data or [] if isinstance(a, dict)]
mapped = [to_item(a) for a in alerts]
severities = [item["severity"] for item in mapped]
counts = dict(Counter(s for s in severities if isinstance(s, str) and s))
return {count: len(alerts), truncated: <unchanged>, items: mapped[:_MAX_ITEMS],
        unavailable: None, severity_counts: counts}
```

## DATA

```python
RepoAlertKind = {
    "count": int,
    "truncated": bool,
    "items": list[RepoAlertItem],        # first 5, GitHub order
    "unavailable": str | None,
    "severity_counts": dict[str, int],   # e.g. {"low": 7, "high": 1}; {} for secret scanning / unavailable
}
```

## Docs (`docs/release-notes.md`)

New section at the top, above `#502`:

```
## Next minor release — per-severity counts in repo alerts (#504)

- `RepoAlertKind.severity_counts: dict[str, int]`: alerts per severity over the whole first page (max 100), not only the 5 `items`. Keys are GitHub's severity strings, unnormalised (e.g. `critical`, `high`, `warning`, `none`); alerts with a null, empty or non-string severity are not counted. Secret scanning and unavailable kinds have `{}`.
- `REPO_ALERTS_CACHE_VERSION` is 2; entries written by older installs are fetched again once.
```

## Commit

`feat(github_operations): per-severity counts in repo alerts (#504)` — tests,
implementation and release note together, all checks passing.
