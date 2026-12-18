# Step 3 — Repo-level security alerts: `caching/repo_alerts.py`, docs

## LLM prompt

> Read `pr_info/steps/summary.md` (section "Repo alerts") and this file. Implement
> Step 3 with TDD: write `tests/github_operations/caching/test_repo_alerts.py` first,
> then the module, then the docs. Do not add package exports. Run the project's
> required checks; commit once.

## WHERE

- New: `src/mcp_workspace/github_operations/caching/repo_alerts.py`
- New: `tests/github_operations/caching/test_repo_alerts.py`
- `docs/verify.md` — § GITHUB SECURITY
- `docs/release-notes.md` — new entry at the top

## WHAT

```python
REPO_ALERTS_CACHE_VERSION = 1
_SUFFIX = "alerts"
_MAX_ITEMS = 5

class RepoAlertItem(TypedDict):
    severity: str | None
    title: str
    url: str            # html_url

class RepoAlertKind(TypedDict):
    count: int          # open alerts on the first page (max 100)
    truncated: bool     # another page exists (Link rel="next")
    items: list[RepoAlertItem]   # first 5
    unavailable: str | None      # "<status>: <GitHub message>"; None when read

class RepoAlerts(TypedDict):
    dependabot: RepoAlertKind
    secret_scanning: RepoAlertKind
    code_scanning: RepoAlertKind
    fetched_at: str     # ISO UTC of the GitHub read (format_for_cache)

def get_repo_alerts(manager: BaseGitHubManager, force: bool = False) -> RepoAlerts: ...
def _read_kind(repo: Repository, path: str, params: dict[str, Any],
               to_item: Callable[[dict[str, Any]], RepoAlertItem]) -> RepoAlertKind: ...
def _fetch(repo: Repository) -> RepoAlerts: ...
def _valid(data: dict[str, Any], now: datetime) -> RepoAlerts | None: ...
```

## HOW

- Imports: `_store` (`PROBLEM_MAX_AGE`, `_save_cache_file`, `cache_file_path`,
  `is_expired`, `load_json`, `new_expiry`, `run_locked`), `.errors.rate_limit_guard`,
  `.._pr_feedback_sources.alert_skip_status`, `utc_now` / `format_for_cache`;
  `BaseGitHubManager` under `TYPE_CHECKING` (see the import-cycle note in
  `caching/__init__.py`).
- Requests like `_security_probes`: `repo.requester.requestJsonAndCheck("GET",
  f"{repo.url}/{path}", parameters={"state": "open", "per_page": 100, **params})` →
  `(headers, data)`.
- Kind table:

| key | path | extra params | item |
|---|---|---|---|
| `dependabot` | `dependabot/alerts` | — | severity `security_advisory.severity`, title `security_advisory.summary` |
| `secret_scanning` | `secret-scanning/alerts` | `hide_secret: "true"` | severity `None`, title `secret_type_display_name` |
| `code_scanning` | `code-scanning/alerts` | `ref: repo.default_branch` | severity `rule.security_severity_level or rule.severity`, title `rule.description` |

  `url = alert.get("html_url") or ""`; missing strings → `""`. Severity strings pass
  through unchanged. Never log or store a raw payload (secret-scanning alerts contain
  the secret) — only the whitelisted fields above.
- Module docstring: shared by hub and coordinator; one entry per repo; `force=True` is
  a forced update (not a bypass); errors store nothing; a busy lock skips the write.

## ALGORITHM

```
path = cache_file_path(manager.repo_identifier, _SUFFIX); now = utc_now()
if not force and (cached := _valid(load_json(path, REPO_ALERTS_CACHE_VERSION), now)): return cached
with rate_limit_guard():                                # also covers _get_repository, which lets rate limits through
    repo = manager._get_repository()
    if repo is None: return all three kinds unavailable="repository not accessible", fetched_at=now  # not stored
    alerts = _fetch(repo)                               # 403/404 → unavailable inside _read_kind
run_locked(path, lambda: _save_cache_file(path, {"version": V, "expires_at": new_expiry(now, PROBLEM_MAX_AGE), "alerts": alerts}))
return alerts
```

`_read_kind`: request; on exception `status = alert_skip_status(e)` → if None re-raise,
else return `count=0, truncated=False, items=[], unavailable=f"{status}: {message}"`
(`message = (e.data or {}).get("message")` when `e.data` is a dict, else `str(e)`).
On success: `truncated = 'rel="next"' in` the `Link` header (case-insensitive key
lookup), `count = len(data)`, `items = [to_item(a) for a in data[:_MAX_ITEMS]]`.

`_valid`: entry not expired (`is_expired`), `alerts` is a dict with a str `fetched_at`
and a dict for each of the three kinds → return it; otherwise None.

## DATA

`RepoAlerts` as above. Cache file content:
`{"version": 1, "expires_at": "<iso>", "alerts": RepoAlerts}`.

## Tests (write first; inline payloads, `Mock` manager with
`repo_identifier = RepoIdentifier("o", "r")`, `_get_repository()` returning a `Mock`
repo with `url`, `default_branch="main"` and `requester.requestJsonAndCheck`
side-effect keyed by URL; the autouse `cache_dir` fixture in
`tests/github_operations/conftest.py` isolates the cache file)

- Dependabot: two open alerts → `count == 2`, items map severity / summary / html_url,
  request params contain `state=open`, `per_page=100`.
- 100 Dependabot alerts with a `Link: <...>; rel="next"` header → `count == 100`,
  `truncated is True`, `len(items) == 5`.
- Secret scanning: payload with `secret: "s3cr3t"` → item has severity None and the
  display name; `"s3cr3t"` appears neither in the result nor in the cache file text;
  `hide_secret` sent.
- Code scanning: `security_severity_level` used; null → falls back to `rule.severity`;
  `ref="main"` sent.
- Parametrized over the three kinds × (403, 404): that kind has
  `unavailable` starting with `"403: "` / `"404: "` and the GitHub message, `count == 0`;
  the other kinds are read normally; result is stored.
- Rate limit (403 with `X-RateLimit-Remaining: 0`) → `GitHubRateLimitError`; an
  existing cache entry is unchanged.
- `_get_repository()` raising that rate-limit `GithubException` →
  `GitHubRateLimitError`, for `force=False` (expired entry) and `force=True`; nothing
  stored.
- 500 → `GithubException` propagates; nothing stored.
- Second call within expiry makes no request; expired entry is fetched again;
  `force=True` fetches again and replaces the entry.
- Malformed cache entry (e.g. missing a kind) → fetched again.
- `_get_repository()` returns None → every kind `unavailable == "repository not
  accessible"`, no file written.
- `fetched_at` is set and parses as ISO.

## Docs

- `docs/verify.md` § GITHUB SECURITY: add a short paragraph — reading open alerts
  (`get_repo_alerts`) needs, for a fine-grained token, **Dependabot alerts: Read**,
  **Secret scanning alerts: Read**, **Code scanning alerts: Read**; for a classic
  token `security_events` (`repo` for private repositories). Without access a kind
  reads as unavailable with GitHub's status and message.
- `docs/release-notes.md`: one entry "Next minor release — comment reviews, repo
  alerts, CI aggregate (#502)" with three bullets: CI aggregate behaviour change
  (startup_failure / action_required / stale → failure; neutral / skipped → success;
  waiting / requested → in progress); `PRFeedback.commented_reviews` and
  `[review comment]` in `check_branch_status`; new
  `caching.repo_alerts.get_repo_alerts(manager, force=False)`.
