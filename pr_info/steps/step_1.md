# Step 1: ETag helper, `.prs.json` section, base tips

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_1.md`. Implement this
> step only, test first. Finish with the project's checks passing and one commit's
> worth of changes.

## WHERE

- new `src/mcp_workspace/github_operations/caching/etag.py`
- `caching/pull_requests.py`
- new `tests/github_operations/caching/test_etag.py`
- new `tests/github_operations/caching/test_pull_requests_etag.py`

## WHAT

`etag.py`:

```python
class EtagEntry(TypedDict):
    etag: str
    token_id: str
    data: Any
    expires_at: NotRequired[str]

Convert = Callable[[dict[str, Any], Any], tuple[Any, bool] | None]
# (response headers, raw JSON) -> (data, storable), or None for a wrong shape

def conditional_get(
    requester: Any, token: object, url: str, parameters: dict[str, Any] | None,
    *, stored: Mapping[str, Any], updates: MutableMapping[str, EtagEntry | None],
    valid: Callable[[Any], bool], convert: Convert,
) -> Any: ...

def load_section(value: object, now: datetime) -> dict[str, Any]: ...
    # dict entries that are not expired; {} for anything else

def merge_section(disk: object, updates: Mapping[str, EtagEntry | None], now: datetime) -> dict[str, Any]: ...
```

`pull_requests.py`:

```python
def _conditional(self, url, parameters, *, valid, convert) -> Any: ...
```

## HOW

- Imports in `etag.py`: `make_token_id` (`mcp_workspace.traffic_log`),
  `new_expiry` / `is_expired` (`._store`),
  `Requester.add_parameters_to_url` (`github.Requester`) for the key.
- The request keeps `url` and `parameters` separate (existing fakes read
  `parameters`); only the key joins them.
- `PullRequestCache.__init__`: `_loaded_etags = {} if self._bypass else
  load_section(data.get("etags"), utc_now())`, `_etag_updates = {}`.
- `save()`: add `"etags": merge_section(disk.get("etags"), self._etag_updates, now)`.
  The `save()` condition needs no change: every fetch also dirties the snapshot.
- `_conditional` passes `getattr(self._pr_manager, "github_token", None)` and
  `self._repository().requester`.
- `_base_tip`: URL `f"{repo.url}/branches/{urllib.parse.quote(branch)}"`;
  fallback `repo.get_branch(branch).commit.sha`.
- Update the module docstring of `pull_requests.py` (the `etags` section, base tips).

## ALGORITHM

```
if token is not a str: return None
key = url + parameters; entry = stored.get(key)
if entry is not None and not a dict: updates[key] = None; return None   # before reading token_id
if entry has another token_id: entry = None
elif entry is not None and (bad etag, or not valid(data)): updates[key] = None; return None
answer = requestJsonAndCheck("GET", url, parameters, headers=If-None-Match if entry)
if answer is not a tuple of length 2: updates[key] = None; return None   # unexpected shape
headers, raw = answer
if entry and raw is None: updates[key] = entry; return copy of entry data
result = convert(headers, raw) (None if raw is None); if result is None: updates[key] = None; return None
updates[key] = new entry if storable and headers["etag"] is well formed else None; return data
```

- An answer that is not a `(headers, data)` pair must not raise on unpacking:
  a real manager with a string token over a mock repository (existing tests)
  has to reach today's call. Nothing is logged above DEBUG on this path.
- ETag format: `re.fullmatch(r'(W/)?"[\x21\x23-\x7e\x80-\xff]*"', etag)` on a str.
- Store a deep copy of the data, so later changes by callers don't reach the entry.
- `merge_section`: start from `load_section(disk, now)`; `None` pops the URL;
  otherwise `{"expires_at": new_expiry(now), **entry}`, so a 304 keeps the old expiry.

## DATA

- `conditional_get` → converted data, or `None` = use today's call.
- Base tip entry data: a non-empty SHA string. `convert` accepts a dict with a
  string at `commit.sha`.

## TESTS

- `test_etag.py` (mock requester): first call sends no header and stores; second
  sends `If-None-Match` and a 304 returns stored data; 200 with a new ETag
  replaces; `[]` is data, not a miss; non-str token; other token ID; bad ETag
  (non-str, line break, unquoted), invalid data and a non-dict entry give `None`
  and remove, without raising; bad shape; an answer that is not a `(headers, data)` pair (a plain `Mock`) gives
  `None` without raising; `storable=False` removes; missing response ETag removes; a
  `GithubException` propagates; a fresh header dict per request;
  `merge_section` expiry and per-URL merge.
- `test_pull_requests_etag.py` (`_Env` with `manager.github_token = "t"` and a
  fake requester that knows ETags): base tip 304 / 200 / fallback to
  `get_branch`; one entry per base branch; section survives a new snapshot and a
  save inside the 60 s window; `bypass_prs` sends no header and stores; a cache
  file without `etags` loads.
- Slow or integration tests: none.
