# Step 1 — Run GitHub tools in threads (server sink), write lock, one-time import

Read `pr_info/steps/summary.md` first (section "1. GitHub tools run in threads").

## LLM prompt

> Implement step 1 of `pr_info/steps/summary.md` as described in
> `pr_info/steps/step_1.md`. Write the tests first, then the code. Do not change
> `ToolSpec.fn` of any tool; the wrapping happens only in `FastMCPSink`. One commit.

## WHERE

- `src/mcp_workspace/server.py` — `FastMCPSink`
- `src/mcp_workspace/toolset/_github_common.py` — new `preload_github_modules()`
- `src/mcp_workspace/toolset/github_read.py` — read-after-write note in the
  docstrings of `github_issue_view`, `github_issue_list`, `github_pr_view` and
  `github_subissue_list`
- `tests/_fake_github_api.py` (new), `tests/test_server_github_threads.py` (new)
- `tests/toolset/tool_schemas/*` — refresh the snapshot for the changed description
- `docs/ARCHITECTURE.md` — new section "10. GitHub Tools in Threads"

## WHAT

```python
# toolset/_github_common.py
_preload_lock = threading.Lock()

def preload_github_modules() -> None:
    """Import the GitHub modules once, under a lock, before a GitHub tool runs."""

# server.py
_THREADED_EXTRA = frozenset({"get_base_branch"})

class FastMCPSink:
    def __init__(self, mcp: FastMCP) -> None: ...      # adds self._github_write_lock = asyncio.Lock()
    def add(self, spec: ToolSpec) -> None: ...          # registers _threaded(spec) or spec.fn
    def _threaded(self, spec: ToolSpec) -> Callable[..., Awaitable[Any]]: ...

def _runs_in_thread(spec: ToolSpec) -> bool:
    """GitHub group or get_base_branch, and not already async."""
```

## HOW

- `_threaded` returns an `async def wrapper(**kwargs)` decorated with
  `functools.wraps(spec.fn)` (keeps `__name__`, `__doc__`, `__wrapped__`, so
  `inspect.signature` and FastMCP's schema are unchanged).
- `preload_github_modules` imports, inside the lock and inside the function body
  (never at module top level — `tests/test_startup_performance.py`):
  `mcp_workspace.github_operations`, `.issues`, `.pr_manager`, `.formatters`,
  `.issues.issue_prs`. Python caches imports, so later calls only cost the lock.
- `server.py` imports `preload_github_modules` from `mcp_workspace.toolset._github_common`
  (allowed by `tach.toml`: server → toolset). If tach/import-linter reject the
  private-module import, export it from `mcp_workspace.toolset` instead.
- `github_issue_view` docstring gets one paragraph: "A view sent together with a
  write may show the state before the write, and body_file is written only after
  GitHub answered: read the result in a later step."
- `github_issue_list`, `github_pr_view` and `github_subissue_list` docstrings
  each get one sentence: "A call sent together with a GitHub write may show the
  state before the write: read the result in a later step."

## ALGORITHM

```
async def wrapper(**kwargs):
    def run(): preload_github_modules(); return spec.fn(**kwargs)
    if spec.read_only: return await asyncio.to_thread(run)
    async with self._github_write_lock:
        return await asyncio.to_thread(run)
```

## DATA

No new data types. The sink holds one `asyncio.Lock`, shared by all GitHub
write tools of that server.

## TESTS (write first)

`tests/_fake_github_api.py` — reusable fake for this and later steps:

```python
class FakeGitHubApi:
    """Answers PyGithub's raw requests from routes; records every request."""
    def __init__(self) -> None: self.calls: list[tuple[str, str]] = []; self.routes = {}
    def route(self, verb: str, path: str, status: int, body: Any) -> None: ...
    def fail(self, verb: str, path: str, exc: Exception) -> None: ...   # raise instead
    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Patch github.Requester.Requester._Requester__requestRaw."""
```
`calls` records `(verb, full request URL)`, query string included, so tests
can assert parameters such as `per_page=100` (steps 4 and 6). Only route
matching ignores the query: it matches verb + URL path. GraphQL requests are
`POST /graphql` and may be answered by a callable that receives the request body.
Unknown routes answer 404. Also usable without pytest (`install_global()`),
for the fresh-process script.

`tests/test_server_github_threads.py`:
- `test_search_files_answers_while_github_tool_runs` — register a fake spec
  `github_hold` (group `workspace.github`, read-only) whose body waits on a
  `threading.Event`, plus the real `search_files`; start `github_hold` via
  `mcp.call_tool`, then `search_files`; assert `search_files` returns while the
  event is still unset; then set it. No timing assertions.
- `test_github_writes_run_in_order_reads_do_not_wait` — 5 fake write tools
  appending to a list; `asyncio.gather` them; order equals send order. A fake
  read completes while a fake write is held open.
- `test_github_tool_schemas_unchanged` — `create_server(...).list_tools()` equals
  the list from a FastMCP where every `spec.fn` is added directly.
- `test_tool_frame_runs_in_worker_thread` — a fake GitHub tool body calls
  `traffic_log._call_chain()`; the chain names the tool (traffic log lines
  still name the calling tool).
- `test_fresh_process_first_calls_both_succeed` (marker `git_integration`) —
  write a script to `tmp_path`, run it with `sys.executable` (env: `PYTHONPATH`
  = `src` + repo root, `GITHUB_TOKEN=dummy`, `HOME` and `USERPROFILE` =
  `tmp_path` so no real config or cache is read). The script creates a git repo
  with origin `https://github.com/owner/repo.git` and local branches only:
  one commit on `main`, branch `develop` from it with one more commit, then
  branch `5-x` from `develop` with one commit (checked out). It sets up
  `logging.basicConfig(filename=<tmp_path>/debug.log, level=logging.DEBUG)`,
  installs `FakeGitHubApi` globally (repo, issue #5 without comments and
  without a Base Branch section, `GET /repos/owner/repo/issues/5/comments` →
  `[]`, GraphQL → null issue; the PR lookup gets the default 404), builds
  `create_server`, and sends `get_base_branch` and `github_issue_view(number=5)`
  together with `asyncio.gather` as the first calls. Assert `get_base_branch`
  returns exactly `develop` (the merge-base result; the "main" fallback would
  hide a swallowed failure); the view is a real issue view: it does not start
  with `Error:` and contains `#5`; none of the script output, stderr and
  `debug.log` contains "partially initialized" or "cannot import name".

Existing tests that must keep passing unchanged: `tests/toolset/test_toolset.py`,
`tests/test_startup_performance.py`, `tests/toolset/test_toolset_imports.py`.

Slow / integration tests exercising this step: the fresh-process test above
(`git_integration`); `tests/test_startup_performance.py` (`performance`).

## Docs

`docs/ARCHITECTURE.md`, new section "10. GitHub Tools in Threads": which tools
run in threads; why only the sink wraps them; the write lock (asyncio, order
kept); the one-time import and why; accepted limits: a cancelled write releases
the lock while its thread runs (like `git_write_lock`), one shared default
thread pool, reads overlapping writes.
