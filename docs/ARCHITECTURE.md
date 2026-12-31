# Architecture Guide

This document describes the architectural principles and enforcement tools for the mcp_workspace project.

## Architecture Overview

The project follows a layered architecture pattern:

```
┌──────────────────────────────────────────────────────┐
│  Entry Point (main.py)                               │  ← Application entry
├──────────────────────────────────────────────────────┤
│  MCP Server (server.py)  │  CLI checks (cli/)        │  ← Protocol implementation / verify
├──────────────────────────────────────────────────────┤
│  Toolset (toolset/)                                  │  ← Framework-neutral tool specs
├──────────────────────────────────────────────────────┤
│  checks/                                             │  ← Branch-status checks
├──────────────────────────────────────────────────────┤
│  file_tools/  │  git_operations/  │  github_operations/  │  ← Business logic
├──────────────────────────────────────────────────────┤
│  config  │  constants  │  utils                      │  ← Utilities
├──────────────────────────────────────────────────────┤
│  Shared Libs (mcp_coder_utils)                       │  ← External shared libraries
└──────────────────────────────────────────────────────┘
```

### Layer Responsibilities

| Layer | Purpose | Can Import From |
|-------|---------|-----------------|
| **Entry** | Application startup and initialization | All layers below |
| **Protocol** | Builds a FastMCP server per call from `tool_specs` | Toolset, Tools, Utilities |
| **CLI** | `mcp-workspace verify`: runs file-access, git and GitHub checks and formats the sections (`cli/verify_formatting.py` is imported by mcp_coder) | Tools, Utilities, `mcp_coder_utils.verify_render` |
| **Toolset** | Defines every tool as a `ToolSpec`, bound to one project directory | checks, Tools, Utilities |
| **checks** | Branch-status checks | Tools, Utilities |
| **Tools (upper)** | file_tools, github_operations | git_operations, Utilities |
| **Tools (lower)** | git_operations | Utilities only |
| **Utilities** | config, constants, utils | N/A (leaf modules) |
| **Shared Libs** | Logging and filesystem helpers (`fs`: line endings, path containment) via `mcp_coder_utils` (external package) | N/A (external) |

## Architectural Principles

### 1. Dependency Flow

Dependencies flow **downward** only:
- Entry → Protocol → Toolset → Tools → Utilities
- Higher layers depend on lower layers
- Lower layers never depend on higher layers
- Prevents circular dependencies

### 2. MCP Isolation

MCP protocol concerns are isolated to `server.py`: `create_server` builds a fresh
`FastMCP` and registers every spec from `toolset.tool_specs` through `FastMCPSink`.
`main.py` parses arguments and calls `run_server`; it does not import `mcp`.

The toolset and file tools remain **MCP-agnostic** for:
- Reusability in non-MCP contexts (see [LIBRARY_USE.md](LIBRARY_USE.md))
- Easier testing
- Clearer separation of concerns

### 3. Library Isolation

External libraries are isolated to specific modules:

| Library | Used By | Rationale |
|---------|---------|-----------|
| `mcp` | server.py | Protocol implementation only |
| `git` (GitPython) | git_operations/ | Git functionality isolated |
| `gitdb` (via GitPython) | git_operations/core.py | Repo close without GitPython's forced gc |
| `github` (PyGithub) | github_operations/ | GitHub API access isolated |
| `requests` | github_operations/ | HTTP requests isolated |
| `yaml` (PyYAML) | github_operations/security_rows.py | Local dependabot / CodeQL workflow checks |
| `subprocess` | git_operations/verification.py, git_operations/_subprocess_git.py | external binaries; network git with a timeout |
| `truststore` | `_ssl.py`, activated eagerly by `main.py` | OS trust store for GitHub TLS (see below) |
| `structlog` | mcp_coder_utils.log_utils (external) | Logging setup centralized in external package |

### 4. Fast Startup via Lazy Imports

The MCP server is spawned as a fresh OS process on every launch, so import cost
is paid every time (and is amplified on cold start by antivirus file scanning).
PyGithub and GitPython together pull in ~200 extra module files.

To keep startup fast, the heavy libraries are imported **lazily, inside the tool
functions that need them**, rather than at module top level:

- `toolset/` imports `github_operations`, `git_operations`, and the
  branch-status checks inside the tool closures and the helpers they call, so
  building the specs with `tool_specs(...)` loads neither library; they load
  when a git/GitHub tool first runs.
- `file_tools/move_operations.py` imports the git-move helpers inside `move_file`
  only, so the common read/write/edit/list/search path never loads GitPython.
- `reference_projects.py` imports `clone_repo` inside `ensure_available`.
- `main.py` imports `cli.verify` only inside the `verify` branch;
  `tests/test_main_verify.py` asserts that importing `mcp_workspace.main`
  loads neither `git`, `github`, `yaml` nor `mcp_workspace.cli`.

**This is load-bearing, not incidental.** `tests/test_startup_performance.py`
asserts that importing `mcp_workspace.server` does **not** eagerly import
`github`/`git` and that a full process import stays under three seconds;
`tests/toolset/test_toolset_imports.py` asserts that importing the toolset and
calling `tool_specs(...)` loads neither, nor `mcp`. Keep
new imports of these libraries inside function bodies, not at module top level.

These lazy imports do not change the architecture graph: import-linter/tach (via
`grimp`) still see them, and the layering (higher layers may import lower) is
unchanged.

### 5. Truststore Activation (TLS trust)

`truststore.inject_into_ssl()` makes Python's TLS use the OS certificate store
(needed for corporate-proxy CA bundles). It must be active before the **first
Python TLS handshake** — which in this server means any GitHub HTTPS call,
whether via PyGithub or the raw `requests` download in
`github_operations/ci_results_manager.py`. (It is irrelevant to the stdio
transport, `git`, and the `gh` CLI, which don't use Python's `ssl`.)

Activation is eager at the entry point: `main()` calls `ensure_truststore()`
once at startup, after logging and before `run_server()`. This is a single,
design-enforced guarantee owned by the entry point (per `_ssl.py`'s rule that
activation is the application's decision, never an import side effect). It does
not depend on *how* or *whether* any GitHub client is later constructed, and it
covers the raw-`requests` path as well as PyGithub — so individual call sites
never have to remember to activate it.

`ensure_truststore()` is idempotent and cheap; the expensive part of startup
(PyGithub/GitPython, ~530 modules) is deferred via lazy imports — truststore
activation is **not** what made startup slow, so there is no reason to defer it
and trade the guarantee away.

### 6. Forward-Slash Project-Relative Paths

Every project-relative path the server emits is forward-slash separated on every
platform — in structured return values and prose error messages alike. Callers
feed these paths straight back into other tools, so a Windows `src\foo.py` in one
result becomes a mismatch or a doubled prefix in the next call.

**Absolute paths stay native.** `edit_file`'s `File not found: {abs_path}`,
`path_utils._outside_error` and the containment wrapper in
`path_utils.normalize_path` keep OS separators: they are not fed back into
tools, and `C:/Users/...` reads worse than it helps. The wrapper's `fs` part
(`mcp_coder_utils.fs.check_path_within`) also prints native paths — `{path}` as
given, the root resolved.

The rule is enforced at two sources, not per call site:

- `directory_utils._discover_files` — every listing and search tool
  (`list_directory`, `search_files`, and their reference-project variants
  when they read a local folder; at `origin/<default>` paths come from the
  git tree, which is forward-slash already).
  It takes an optional `skip` callback, called for every entry; `list_files`
  uses it to drop gitignored entries and prune gitignored directories during
  the walk. `list_accessible_files` wraps the same gitignore predicate so an
  entry is skipped only when gitignore skips it and no `.mcp-file-access`
  rule exposes it (see [Access Layer](#7-access-layer)).
- `path_utils.normalize_path` — the relative path returned alongside the
  absolute one.

A new path source belongs next to these, not behind a local `replace("\\", "/")`.

**This is load-bearing.** CI runs on `ubuntu-latest` only, where backslashes never
appear, so CI cannot catch a regression. The guard is
`tests/test_path_separator_invariant.py`, which asserts the invariant across tools.

### 7. Access Layer

Effective access to a path is the gitignore default overridden by the
`.mcp-file-access` rules (see [file-access.md](file-access.md#access-rules-mcp-file-access)).
It is computed in `file_tools/` and enforced in `toolset/`:

```
file_tools/access_rules.py            parse + match the rules file; pattern classes (pure)
file_tools/directory_utils.py         gitignore default (rules, walk)
file_tools/verification.py            verify_file_access: rules-file check (startup)
        │
        ▼
file_tools/file_access._access        gitignore default + rules override
        │
        ▼
toolset/_context.check_readable / check_writable    enforcement
```

- `access_rules.py` parses the rules file into `AccessRules` (rules, or the
  problems that make it invalid) and matches with
  `PathSpec.from_lines(AccessRulePattern, …)` (gitignore semantics;
  case-insensitive on win32 through a `(?i)` regex prefix, not by
  lower-casing), last match wins. Its `GlobPattern` class gives
  `search.py` globs the same win32 case-insensitivity. Nothing is cached
  across calls, so a fixed file applies without a restart; walks and tree
  checks load it once and pass it down.
- `file_access._access` is the one decision function: `.git` is hidden;
  the last matching rule overrides the gitignore default; the rules file is
  capped at read-only; an invalid rules file leaves committed paths read-only
  and ignored paths hidden. It returns the most restrictive result across the
  spellings `is_path_gitignored` checks (as given, canonical, through links).
- Public helpers on top of it: `get_file_access`, `require_access` (raises
  every refusal), `check_tree_access` (an unpruned walk of a `move_file` /
  `delete_directory` tree) and `list_accessible_files` (the listing / search
  walk).
- `toolset/_context.check_readable` / `check_writable` wrap `require_access`
  for the workspace tools. The reference tools use the access layer only in
  their local-folder fallback, where `toolset/reference.py` calls
  `require_access` directly for `read_reference_file` (see
  [Reference Reads](#8-reference-reads)).
- `is_path_gitignored` and `list_files` stay gitignore-only in
  `directory_utils`, for `check_file_size` and library callers.
- `file_access` imports from `directory_utils`, never the reverse at import
  time; `directory_utils` re-exports `FileAccess`, `get_file_access`,
  `validate_access_rules`, `verify_file_access` and `FileAccessVerification`
  through a lazy module `__getattr__`.
- Keep the module path `mcp_workspace.file_tools.directory_utils`: mcp_coder
  imports from it and silences its logger by name.

### 8. Reference Reads

`read_reference_file`, `list_reference_directory` and `search_reference_files`
read a reference project's `origin/<default>` from git objects, not its working
tree; `copy_reference_files` reads the same way, at `origin/<default>` or a
given `ref`. Every read-tool call goes through `toolset/reference._reference_call`:

```
toolset/reference._reference_call
  await reference_project_path        lazy clone (ensure_available); a fresh clone counts as fetched
  asyncio.to_thread(one worker thread):
    toolset/_reference_freshness.fetch_if_stale    throttled `git fetch origin`
            │                                       (git_operations/origin_fetch.fetch_origin)
            ▼
    git_operations/ref_snapshot.open_ref_snapshot
            │
            ├─ RefSnapshot   → file_tools: read_content / decode_lines + search_paths,
            │                  paths via path_utils.ref_relative_path
            └─ RefFallback   → local folder: read_file / list_accessible_files /
                               search_files under the access layer (gitignore + .mcp-file-access)
    notes (fetch failure, no usable default branch) attached by _reference_freshness
```

- `git_operations/ref_snapshot.py` owns all GitPython access for reads at the
  ref: default-ref resolution (`origin/HEAD` → `origin/main` →
  `origin/master`), one SHA per call, `list_files()` and `read_bytes()`. It
  raises only `FileNotFoundError`, `IsADirectoryError` or `ValueError`. Each
  call opens and closes its own `Repo`; nothing is cached.
- `git_operations/origin_fetch.py` runs the fetch through `run_git_timed`,
  retrying once unless it timed out. It opens the folder itself (no parent
  search) and skips a repository without `origin`. It also provides
  `fetch_origin_pruned` (one attempt, `--prune`, default timeout) for
  `git_branch(update=True)`; the fast-forward is
  `branches.fast_forward_current_branch`.
- `toolset/_reference_freshness.py` holds the throttle and the notes. The
  interval, clone locks, clone-failure cache, fetch locks and fetch records live
  in `WorkspaceContext` (`reference_fetch_interval_minutes`,
  `reference_state`), so they belong to one `tool_specs(...)` call.
- `file_tools` never imports GitPython: it works on injected bytes
  (`read_content`, `decode_lines`) and an injected file list and reader
  (`search_paths`). `toolset` imports `git_operations` lazily inside functions,
  keeping server startup free of GitPython.
- `git(..., reference_name=...)` (`toolset/git.py`) uses the same
  `fetch_if_stale` before running its command.
- `copy_reference_files` reads through the same `fetch_if_stale` and
  `open_ref_snapshot`, and is the one reference tool that writes, to the
  workspace (see [Reference Copies](#9-reference-copies)).

### 9. Reference Copies

`copy_reference_files` (`toolset/reference_copy.py`, group
`workspace.reference`, `read_only=False`) writes reference files into the
workspace with the bytes `git checkout` would write. It runs in two phases:

```
toolset/reference_copy.copy_reference_files
  validate files, plan destinations (no git, no locks):
    normalize_path, check_readable / check_writable, duplicates (fold_path),
    inside-a-reference refusal, order (.gitattributes first)
  phase 1  asyncio.to_thread(read_sources)              no locks
           toolset/_reference_copy_source.py
             fetch_if_stale → open_ref_snapshot(ref) → RefSnapshot.read_entry
             unresolved ref → fetch_if_stale(force=True) → one retry
             local folder → raw bytes under the reference's access layer
  phase 2  real run: file locks (deduped, sorted), then git_write_lock
           dry run: no locks
           asyncio.to_thread(apply_items)
           toolset/_reference_copy_run.py
             git_operations/checkout_render.open_checkout → CheckoutRepo | None (non-git)
             per item: render → compare → decide() → write / chmod / stage
             one confirming index read for staged items
           toolset/_reference_copy_diff.py    dry-run diffs, capped across items
```

- Phase 1 reads every source at one commit before any lock is taken, so a
  slow fetch never blocks the workspace write tools.
- `git_operations/checkout_render.py` owns the workspace-side git calls:
  `core.fileMode`, the object format, one full index read (`ls-files -s -z`,
  keyed by `fold_path`), the `filter` attribute, rendering
  (`cat-file --filters --path=<dest>`, reading the reference's objects through
  `GIT_ALTERNATE_OBJECT_DIRECTORIES`), hashing (`hash-object --path`) and
  staging (`git add --chmod`). Git failures leave it as `ValueError`.
- `decide()` and `destination_mode()` are pure: the outcome for one item is
  table-tested without git or disk. Git and disk I/O stay in `apply_items`.
- `file_tools/byte_writer.py` writes bytes atomically and sets the executable
  bit; it does not import GitPython.
- `utils/git_paths.fold_path` is the one path-folding rule (case-folded on
  Windows); `file_tools/path_utils._folded` calls it, so the access layer and
  the copy key paths the same way.
- Layering is unchanged: the toolset modules import `git_operations` only
  inside functions, and `is_binary` (`git_operations/conflicts.py`) is
  imported inside the diff function, so `tool_specs(...)` still loads no
  GitPython.

### 10. GitHub Tools in Threads

The GitHub tools are sync and wait on the network for up to ~30 s per request.
Run on the event loop, one slow call would block every other tool. The server
sink (`server.FastMCPSink.add`) therefore registers every spec of the
`workspace.github` group, plus `get_base_branch`, as an `async def` wrapper that
runs the tool body through `asyncio.to_thread`.

- Only the sink wraps them. `ToolSpec.fn` stays sync, so library users of
  `tool_specs(...)` see the same callables. `functools.wraps` keeps name,
  docstring and signature, so FastMCP builds the same schema.
- GitHub writes (`read_only=False`) share one `asyncio.Lock` per sink: they run
  one at a time, in the order sent, and hold no pool thread while waiting.
  Reads run freely.
- Before a tool body runs, the worker thread calls
  `toolset/_github_common.preload_github_modules()`, which imports the GitHub
  modules under a `threading.Lock`. They import each other in a circle; two
  first imports in parallel threads otherwise fail with "partially initialized
  module". The import cannot happen at server start (startup performance), and
  the helper lives in `toolset/` because `tach.toml` does not let `server`
  import `github_operations`.

Accepted limits:

- A cancelled write releases the lock while its thread still runs, as with
  `git_write_lock`; the next write may start before it ends.
- GitHub tools, the git tools and `check_branch_status` share the default
  thread pool.
- A read sent together with a write may show the state before the write; the
  read tools' descriptions say so.

Request flow of `github_issue_view` (`toolset/_issue_view.py`):

```
enable_connection_stop(client)            # opt-in for this call
read_cached_issues(repo)                  # cache baseline, no request
get_issue_for_view(number)                # GET issue (+ base-branch trust lookup
                                          #   where it applies); GET comments,
                                          #   100 per page, only when there are any
query_issue_links(number)                 # one GraphQL: PRs, closer, linked
                                          #   branches, blockedBy, blocking
update_cached_issue(repo, issue, base)    # only an existing, older entry
```

- 2 requests, 3 with comments; plus the repository GET the first time per
  process.
- After a connection failure, also a swallowed one in the trust lookup, no
  further request is sent: the GraphQL query is skipped (PR, linked branches
  and blockers render "unknown (lookup failed)") and so is the cache update, so
  an empty base branch never reaches the cache.
- The `Blocked by:` / `Blocking:` lines show only when the payload's total is
  positive; after a GraphQL rate limit they show "N total".

`github_subissue_list` sends 2 requests: the REST parent load
(`list_sub_issue_rows`, which rejects PRs and reports transferred issues), then
`query_sub_issue_rows`. Markers and work order read the rows directly.

Combined GraphQL reads (`github_operations/issues/graphql_reads.py`):

- `query_issue_links` (closing PRs and closer, linked branches, `blockedBy`,
  `blocking`) and `query_sub_issue_rows` (sub-issues with title, state, author,
  repository, open-blocker count and blockers) each fetch in one request what
  took one request per part before.
- Sent via `requestJsonAndCheck`, not `graphql_query`, so a partial answer
  keeps its readable parts. Each part is parsed on its own: a null part is
  `None` ("unknown (lookup failed)"); an answer without `data` leaves every
  part `None`.
- `RATE_LIMITED` is detected with `caching.errors.graphql_rate_limit_error`:
  the links query marks the result rate-limited, the sub-issue query raises the
  rate-limit error.

Stop after a connection failure (`github_operations/_client.py`): the request
wrapper installed by `_install_traffic_log` checks the client's
`ConnectionStop`, attached per call by `enable_connection_stop`. A requests
`ConnectionError` or `Timeout` sets `stop.failed`; from then on every request
raises `ConnectionSkipped` (a `requests.ConnectionError` subclass) without
being sent, so existing handlers treat it as a network failure and helpers
that swallow errors still stop later requests. `RetryError`, HTTP and
permission errors do not set it. `github_issue_view`, `github_subissue_list`
and `get_base_branch` (one stop shared by its two clients) enable it, so a
weak connection costs one timeout per call.

### 11. Replace in Files

`replace_in_files` (group `workspace.write`) is a regex find and replace across
the files matching a glob. `file_tools/replace.py` holds matching, writing and
the reply text; `toolset/write.py` registers the tool and takes the file locks.

```
toolset/write.replace_in_files
  compile_replacement          invalid pattern or replacement: no file is read
  list_targets                 accessible files matching the glob
  real run only: lock every target (deduped, sorted)
  run_replace
    plan_replacements          all new bytes in memory
    preview  → format_preview
    real run → check expected_count and require_access
             → read the git index
             → _write_changes → _format_result
```

- A real run locks every target before reading, then reads each once.
- The work inside the async tool is synchronous, as in `edit_file`, so no other
  file tool runs in between.
- A file with matches that may not be written refuses the whole real run, also
  if its content would not change.
- The git index is read before the first write, so a git error leaves everything
  untouched. The `git_operations` import is lazy.
- A failed write restores the old content of the files already written. The old
  permission bits are set on the temporary file before the swap
  (`byte_writer.write_bytes_atomically`).

## Architecture Enforcement Tools

We use three tools to enforce architectural boundaries, and deptry for dependency declarations:

### 1. import-linter

**Purpose:** Contract-based import validation

**Configuration:** `.importlinter`

**What it checks:**
- Layered architecture (dependency flow)
- Library isolation (external dependencies)
- Test independence

**Run:**
```bash
# Windows
tools\lint_imports.bat

# Linux/Mac
./tools/lint_imports.sh
```

### 2. tach

**Purpose:** Module boundary enforcement

**Configuration:** `tach.toml`

**What it checks:**
- Layer dependencies
- Module coupling
- Circular dependency prevention

**Run:**
```bash
# Windows
tools\tach_check.bat

# Linux/Mac
./tools/tach_check.sh
```

### 3. vulture

**Purpose:** Dead code detection

**Configuration:** `vulture_whitelist.py`

**What it checks:**
- Unused functions and classes
- Unused imports
- Unreachable code

**Note:** Some code appears unused but is called dynamically (MCP handlers, pytest fixtures). These are whitelisted in `vulture_whitelist.py`.

**Run:**
```bash
# Windows
tools\vulture_check.bat

# Linux/Mac
./tools/vulture_check.sh
```

### 4. deptry

**Purpose:** Dependency declaration check

**Configuration:** `[tool.deptry]` in `pyproject.toml`

**What it checks:**
- Imports in `src` that are not declared, or only arrive transitively
- Declared runtime dependencies that `src` does not import
- Dev-only packages imported from `src`

**Run:**
```bash
# Windows
tools\deptry_check.bat

# Linux/Mac
./tools/deptry_check.sh
```

## Running All Checks

Run all quality and architecture checks at once:

```bash
# Windows
tools\run_all_checks.bat

# Linux/Mac
./tools/run_all_checks.sh
```

This runs:
1. Code formatting (ruff format, ruff `I`)
2. Linting (ruff)
3. Linting (pylint)
4. Type checking (mypy)
5. Tests (pytest)
6. Import contracts (import-linter)
7. Architecture boundaries (tach)
8. Dead code (vulture)
9. Dependency declarations (deptry)

## CI/CD Integration

`.github/workflows/ci.yml`. These names are the check names a PR reports, so renaming one breaks required status checks.

### Every Push, PR and Dispatch

- `push-checks` matrix: ruff-format, ruff, mypy, no-url-deps, pylint
- file-size
- unit-tests
- git-integration-tests
- check-github-secrets
- github-integration-tests (skipped when `check-github-secrets` finds no credentials)

### PRs Only

- check-forbidden-folders
- `pr-checks` matrix: import-linter, tach, vulture, deptry

**Why PR-only?** Architecture checks are more expensive and are most valuable when reviewing code changes.

### PRs and Pushes to `main`

- coverage: reporting only, never a gate. Runs when unit-tests and git-integration-tests succeeded and github-integration-tests succeeded or was skipped.

## Common Violations and Fixes

### ❌ Circular Import

**Error:**
```
Detected 1 cycle:
  mcp_workspace.file_tools.file_operations
  -> mcp_workspace.file_tools.path_utils
  -> mcp_workspace.file_tools.file_operations
```

**Fix:**
- Move shared functionality to a new module
- Use dependency injection
- Refactor to remove the circular dependency

### ❌ Layer Violation

**Error:**
```
mcp_workspace.file_tools cannot import mcp_workspace.server
(higher layer importing lower layer)
```

**Fix:**
- File tools should not know about the server
- Pass dependencies as function parameters
- Use dependency inversion principle

### ❌ Library Isolation Violation

**Error:**
```
mcp_workspace.file_tools.file_operations imports 'git' directly
(should only be imported by git_operations)
```

**Fix:**
- Use `git_operations.py` functions instead of importing GitPython directly
- Maintains abstraction layer
- Makes testing easier (mock one module, not many)

## File Size Guidelines

Keep files manageable for LLM context windows:

**Maximum recommended:** 750 lines

**If a file exceeds this:**
1. Consider splitting into multiple modules
2. If splitting isn't practical, add to `.large-files-allowlist` with justification
3. Check with: `mcp-coder check file-size --max-lines 750`

## Adding New Modules

When adding new functionality:

1. **Determine the layer** - Where does it belong?
   - Tools? Protocol? Utilities?

2. **Update architecture configs:**
   - Add to `.importlinter` if it introduces new boundaries
   - Add to `tach.toml` if it's a new module

3. **Run architecture checks:**
   ```bash
   tools\run_all_checks.bat  # or .sh
   ```

4. **If a tool is dynamically called** (MCP handler, pytest fixture):
   - Add to `vulture_whitelist.py`

## References

- [Import Linter Documentation](https://import-linter.readthedocs.io/)
- [Tach Documentation](https://docs.gauge.so/tach/)
- [Vulture Documentation](https://github.com/jendrikseipp/vulture)
