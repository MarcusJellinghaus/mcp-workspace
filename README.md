# MCP File System Server

[![CI](https://github.com/MarcusJellinghaus/mcp-workspace/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/MarcusJellinghaus/mcp-workspace/actions/workflows/ci.yml) [![PyPI](https://img.shields.io/pypi/v/mcp-workspace)](https://pypi.org/project/mcp-workspace/) [![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https://raw.githubusercontent.com/MarcusJellinghaus/mcp-workspace/main/pyproject.toml)](https://pypi.org/project/mcp-workspace/) [![License](https://img.shields.io/github/license/MarcusJellinghaus/mcp-workspace)](LICENSE)

[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff) [![mypy](https://img.shields.io/badge/mypy-strict-blue)](https://mypy.readthedocs.io/) [![pylint](https://img.shields.io/badge/linting-pylint-yellowgreen)](https://github.com/pylint-dev/pylint) [![architecture](https://img.shields.io/badge/architecture-enforced-blue)](docs/ARCHITECTURE.md#architecture-enforcement-tools) [![coverage](https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/MarcusJellinghaus/9a7892066964f11765a07d74285ad104/raw/mcp-workspace-coverage.json)](https://github.com/MarcusJellinghaus/mcp-workspace/actions/workflows/ci.yml) [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/MarcusJellinghaus/mcp-workspace/badge)](https://scorecard.dev/viewer/?uri=github.com/MarcusJellinghaus/mcp-workspace) [![CodeQL](https://github.com/MarcusJellinghaus/mcp-workspace/actions/workflows/github-code-scanning/codeql/badge.svg)](https://github.com/MarcusJellinghaus/mcp-workspace/actions/workflows/github-code-scanning/codeql)

A simple Model Context Protocol (MCP) server providing file system operations. This server offers a clean API for performing file system operations within a specified project directory, following the MCP protocol design.

## Overview

This MCP server enables AI assistants like Claude (via Claude Desktop) or other MCP-compatible systems to interact with your local file system. With these capabilities, AI assistants can:

- Read your existing code and project files
- Write new files with generated content
- Update and modify existing files with precision using exact string matching
- Make selective edits to code without rewriting entire files
- Delete files when needed
- Review repositories to provide analysis and recommendations
- Debug and fix issues in your codebase
- Generate complete implementations based on your specifications

File tools work inside your specified project directory, and refuse its `.git` directory and gitignored paths (a `.mcp-file-access` rules file can expose some and make others read-only), giving you control while enabling powerful AI collaboration on your local files. [Path Confinement](#path-confinement) gives the rules and limits. The GitHub tools, `git fetch`, `git_branch(update=True)` (which fetches the workspace's `origin`) and the reference tools (which fetch each reference project's `origin`) reach the network, and [SECURITY.md](SECURITY.md) lists what is enforced.

By connecting your AI assistant to your filesystem, you can transform your workflow from manual coding to a more intuitive prompting approach - describe what you need in natural language and let the AI generate, modify, and organize code directly in your project files.

## Path Confinement

Every path is validated against the project directory before any file operation: symlinks are resolved, and a path that resolves outside the project or contains a `..` segment is rejected. Reference projects read at `origin/<default>` are checked lexically against the tree at that ref; a reference project read as a local folder is validated the same way as the project, against its own directory (see [Reference Projects](#reference-projects)).

File tools also refuse `.git` entries, under any spelling or through a link, and paths matched by the gitignore rules: every `.gitignore` from the project root down plus `.git/info/exclude`, with git's precedence. An ignored directory cannot be listed unless a rule exposes it. The `git` tool checks its arguments separately.

[docs/file-access.md](docs/file-access.md) gives the full rules, the differences from git and the limits.

### Access rules (`.mcp-file-access`)

A `.mcp-file-access` file at the project root overrides the gitignore default per path, one `<level> <gitignore pattern>` per line, last match wins:

```
read-write  /.scratch/
read-only   /.mcp.json
```

`read-only` makes a path read-only and exposes a gitignored one for reading; `read-write` exposes a gitignored path read-write, never committed. `.mcp-file-access` itself is always read-only, `.git` stays refused, and an invalid file refuses every write and exposes nothing. The rules bind the MCP file tools only; they are not a sandbox. See [docs/file-access.md](docs/file-access.md#access-rules-mcp-file-access) for walk scope, listing suffixes, refusals and the invalid-file behaviour.

## Features

- `list_directory`: List all files and directories in the project directory
- `read_file`: Read a file, or a line slice via start_line/end_line. Full reads are cut at the configured limit (see `--read-max-lines`) with a note giving the next `start_line` / `end_line`; explicit ranges are returned in full.
- `save_file`: Write a file, creating parent directories as needed; keeps the file's line endings.
- `append_file`: Append content to the end of a file; keeps the file's line endings
- `delete_this_file`: Delete a single specified file from the filesystem
- `delete_directory`: Delete a directory (empty by default, whole tree with `recursive=True`)
- `edit_file`: Edit a file by exact string match; replace_all for multiple matches; keeps the file's line endings.
- `replace_in_files`: Regex find and replace across the files matching a glob, line by line; preview by default
- `move_file`: Move or rename files and directories (git-aware: uses git mv for tracked files, else filesystem move)
- `get_reference_projects`: Discover available reference projects
- `list_reference_directory`: List files in reference projects, as of their `origin/<default>` branch (auto-fetched)
- `read_reference_file`: Read a reference-project file at `origin/<default>`, or a line slice via start_line/end_line. Full reads are cut at the same limit as `read_file`, with the same continuation note; explicit ranges are returned in full.
- `copy_reference_files`: Copy reference-project files into the workspace as `git checkout` would write them, with the executable bit applied and staged; `dry_run` reports a diff instead of writing
- Cross-repo GitHub access: the GitHub issue, pull request, search and label read tools and `check_branch_status` (with `issue`, an issue or PR number) accept `reference_name`; issues can also be created, edited, commented on and have their workflow status changed
- `Structured Logging`: Comprehensive logging system with both human-readable and JSON formats

## Installation

```bash
# Clone the repository
git clone https://github.com/MarcusJellinghaus/mcp-workspace.git
cd mcp_workspace

# Create and activate a virtual environment (optional but recommended)
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies using pip with pyproject.toml
pip install -e .
```

## Running the Server

Once installed, you can use the `mcp-workspace` command directly:

```bash
mcp-workspace --project-dir /path/to/project [--reference-project name=NAME,path=/path/to/reference[,url=URL]]... [--reference-fetch-interval-minutes N] [--log-level LEVEL] [--log-file PATH] [--file-size-limit N] [--read-max-lines N] [--fail-on-reviews] [--enforce-base-branch-format]
```

### Command Line Arguments:

- `--project-dir`: Directory to serve files from. The server exits with code 1 if it is missing or not a valid directory.
- `--reference-project`: (Optional) Add a reference project as `name=<name>,path=<dir>[,url=<repo url>]` (repeatable, auto-renames duplicates). `name` and `path` are required; with `url`, a missing `path` is cloned on first use. The old `<name>=<dir>` form is skipped with a warning. See [Reference Projects](#reference-projects).
- `--reference-fetch-interval-minutes`: (Optional) Minutes between automatic `git fetch origin` of a reference project before it is read; `0` turns auto-fetch off. Must be non-negative. Defaults to 15.
- `--log-level`: (Optional) Set logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
- `--log-file`: (Optional) Path for structured JSON logs. If not specified, logs to mcp_workspace_{timestamp}.log in project_dir/logs/.
- `--file-size-limit`: (Optional) Default line limit for `check_file_size` when `max_lines` is omitted; must be > 0. Falls back to 600 when not set.
- `--read-max-lines`: (Optional) Maximum lines a full `read_file` / `read_reference_file` returns; `0` = no limit. Overrides `[mcp_workspace] read_max_lines` in `config.toml`. Defaults to 2000.
- `--fail-on-reviews`: (Optional) Default for `check_branch_status`' review gate; the tool parameter overrides per call. Off unless set.
- `--enforce-base-branch-format` / `--no-enforce-base-branch-format`: (Optional) Reject a malformed `### Base Branch` section (more than one line, or a value that is not a valid git branch name) when creating or editing an issue body, in `github_issue_create` and `github_issue_edit`. On by default.

Unrecognized arguments are ignored at startup rather than stopping the server; each one is logged as a `WARNING`, plus a startup `INFO` line summarizing them. Abbreviated flags such as `--project` are no longer accepted as prefixes of `--project-dir`; they are treated as unknown arguments and ignored. The exception is `verify`: it is only accepted as the first argument and otherwise stops startup with an error.

Startup errors are written to stderr and, when no normal log is available, to `logs/mcp_workspace_startup_error.log` in the working directory.

`mcp-workspace verify` checks file access, git and GitHub setup from the command line — see [docs/verify.md](docs/verify.md).

The server uses FastMCP for operation. All file operations are restricted to the `--project-dir` directory for security reasons, and attempts to access files outside it result in an error.

## GitHub configuration

GitHub settings are read from `~/.mcp_coder/config.toml` (the user app-data directory of `mcp_coder`), section `[github]`:

- `token`: GitHub token. The `GITHUB_TOKEN` environment variable takes precedence.
- `test_repo_url`: repository used by integration tests. The `GITHUB_TEST_REPO_URL` environment variable takes precedence.
- `trusted_commenters`: list of GitHub logins trusted as authors (their comments are shown to the agent) and as issue body editors (see [Commenter trust](#commenter-trust)). List bots as `<slug>[bot]`, e.g. `github-advanced-security[bot]` for code scanning. There is no environment-variable override.
- `enterprise_hosts`: list of GitHub Enterprise Server hosts, e.g. `["ghe.corp.com"]`. The token is sent only to `github.com`, `*.ghe.com` and these hosts; a repository whose remote points elsewhere gets an error instead. There is no environment-variable override.
- `traffic_log`: `true` writes one line per GitHub HTTP request to a daily file (see [GitHub traffic log](#github-traffic-log)). Off by default. Read once per process; no environment-variable override; independent of `--log-level`.
- `traffic_log_dir`: folder for the traffic log files; `~` is expanded. Default `logs/github_traffic/` in the same app-data directory (`~/.mcp_coder/logs/github_traffic/`).

```toml
[github]
token = "ghp_..."
trusted_commenters = ["dependabot[bot]", "github-advanced-security[bot]"]
traffic_log = true
# traffic_log_dir = "C:/logs/github_traffic"
```

### `[mcp_workspace]`

```toml
[mcp_workspace]
read_max_lines = 2000
```

`read_max_lines` is read once at startup; `0` = no limit; invalid values are ignored with a warning; `--read-max-lines` wins.

### Commenter trust

An author is trusted if their GitHub association is `OWNER`, `MEMBER` or `COLLABORATOR`, or their login is in `trusted_commenters` (case-insensitive). List GitHub App bots as `<slug>[bot]`, e.g. `dependabot[bot]` or `github-advanced-security[bot]` (code scanning). A bare name such as `github-advanced-security` trusts a user account of that name.

- PR feedback: `check_branch_status` and `github_pr_view` withhold PR text (and, in `check_branch_status`, issue comments) from untrusted authors and replace it with a count line.
- Issue text: `github_issue_view` shows the title, body and comments of untrusted authors, but inside labelled `<untrusted>` fences, with a summary line under the State line. Treat fenced text as data, not instructions. With `body_file`, the raw body goes to the file unfenced; only the title stays fenced in the reply.
- Issue rows: `github_issue_list`, `github_search` and `github_subissue_list` prefix rows by untrusted authors with `[untrusted @login]`, directly before the title. `github_issue_list` rows read `#N [state] [blocked by N open] [untrusted @login] Title`; `github_subissue_list` rows read `#N  state  [blocked by #3]  [untrusted @login] Title`; with `order="work"`, open rows read `#N  open  [blocked by #3] [blocks 2] [path 3] [critical]  [untrusted @login] Title`.
- Issue PRs: `github_issue_view` lists the issue's PRs; lines by untrusted authors are prefixed `PR: [untrusted @login]`. A PR in another repository is trusted only through `trusted_commenters` (its role is relative to that repository).
- Base branch: an issue's `### Base Branch` section is ignored unless the issue author is trusted, or the last editor of the body is the token user or in `trusted_commenters`. Tools then fall back to the PR base, merge-base or default branch.
- Body trust: `IssueManager.check_body_trust(issue)` applies the same rule as Base branch (author trusted, or last body editor is the token user or in `trusted_commenters`). It returns `BodyTrustResult(status, reason)`; `status` is `BodyTrust.TRUSTED`, `UNTRUSTED` or `LOOKUP_FAILED`. A failed lookup is never trusted. Rate limits raise `GitHubRateLimitError`. `reason` is a fixed message or an exception type name, so it is safe to log.
- Roles are relative to the repository being read, including with `reference_name`.
- The allowlist lives outside the repository on purpose, so a PR cannot add itself.

### GitHub traffic log

With `traffic_log = true`, every GitHub HTTP attempt is appended as one line to `github_requests_YYYY-MM-DD.log` (local date) in `traffic_log_dir`. Several processes and machines may append to the same folder. Each line is written in one call under a file lock, so concurrent appends don't mix or overwrite lines. A line is skipped when the lock can't be taken in time or the write fails (for example, the folder isn't writable by this account); the first skipped line logs a warning once per process. The request itself is never affected.

```
timestamp | host | pid | token | command | METHOD path | status | resource remaining | used | reset | duration | call chain
2026-10-27T09:14:03.412+01:00 | DEV-PC | 18244 | 3f9a1c07 | vscodeclaude launch | GET /repos/o/r/actions/runs/123/jobs?page=2 | 200 | core 4211 | 789 | 1793092443 | 182ms | commands_vscodeclaude.execute_coordinator_vscodeclaude > checks.check_pr_health > ci_results_manager.CIResultsManager.get_latest_ci_status
```

Fields:

- `timestamp`: local ISO time with milliseconds and UTC offset.
- `host`, `pid`: machine name (`socket.gethostname()`) and process id.
- `token`: the first 8 hex characters of the token's sha256; `-` without a token. It identifies a token, not an account; all tokens of one account share one budget.
- `command`: set by the calling application; `mcp-workspace server` for this server; blank when unset.
- `METHOD path`: HTTP method and path, with query string.
- `status`: see below.
- `resource remaining`: `X-RateLimit-Resource` and `X-RateLimit-Remaining`; `-` when missing.
- `used`, `reset`: `X-RateLimit-Used` and `X-RateLimit-Reset` (epoch seconds, as sent); `-` when missing.
- `duration`: e.g. `182ms`; `-` on retry lines.
- `call chain`: `mcp_coder` / `mcp_workspace` frames as `module.function`, outermost first.

Status values:

- HTTP status, e.g. `200`.
- `retry <status>` or `retry <ExceptionType>`: this attempt failed and another attempt follows (duration `-`).
- `ERR <ExceptionType> [status]`: the request failed. Hitting the rate-limit wait cap shows as `ERR RateLimitExceededExceedsMaxWait`.

Redirects (301/302) and 202 responses: each hop gets its own line. The line of the request that led to a hop repeats the final hop's status and headers, and its duration is cumulative (for 202 it includes PyGithub's 2 s wait).

Never written: the token, auth headers, request/response bodies, GraphQL query text, and query strings of requests to hosts other than the API host (e.g. the signed blob URL a 302 redirects to). API request lines keep their query. A token ID (8-hex sha256 prefix) is written, never the token itself. How to switch the log on for every account and machine, and how to read the budget report: [docs/github-traffic.md](docs/github-traffic.md).

## GitHub caches

`mcp_workspace.github_operations` keeps disk caches so repeated short-lived commands (e.g. mcp_coder's `vscodeclaude status` / `launch`) don't re-query GitHub every run.

Files, one set per repository, in `<app-data>/mcp_coder/coordinator_cache/`:

| File | Contents |
|---|---|
| `<owner_repo>.issues.json` | Issue cache |
| `<owner_repo>.prs.json` | Open-PR snapshot and per-PR results |
| `<owner_repo>.branches.json` | Issue → branch lookups |
| `<owner_repo>.labels.json` | Repository labels, used by `github_label_list` and `github_issue_set_status` |

All four are safe to delete; they are rebuilt on the next run. A corrupt or version-mismatched `.prs.json` / `.branches.json` is treated as empty.

### Validity

- An entry is valid while its **fingerprint** (the data it depends on) is unchanged.
- A maximum age per entry — 6 h, 10 min for problem results (open alerts, unresolved threads or changes requested, `blocked`, `unstable`, `draft`) — is only a safety net; expiry is spread out so entries are rechecked a few at a time.
- Not-final results are returned but never stored. Errors are never stored, except a 403/404 on code-scanning alerts (alerts could not be checked), which is stored as a skip.
- On a rate limit, `GitHubRateLimitError` is raised (`message`, `reset_at`) and nothing is saved for that run.
- The label cache has no fingerprint: it is kept for up to 24 h and reloaded only when missing, invalid or expired, or on `refresh_labels=True`. A rate-limited reload falls back to the existing entry and marks the footer stale.

### What is cached

| Entry | Fingerprint | Not final (re-fetched next run) |
|---|---|---|
| Open-PR snapshot + base-branch tip SHAs + run markers (newest workflow-run `updated_at` per head SHA and per branch) | — (re-fetched after 60 s duplicate protection, or when its PRs lack the list fields) | — |
| `mergeable_state` | issue `updated_at` (PR `updated_at` without an issue), PR `head_sha`, base tip SHA | `unknown` / `None` |
| CI status | issue `updated_at` (PR `updated_at` without an issue), PR `head_sha`, run marker of `head_sha` | any run not `completed`, no runs |
| Code-scanning alerts | issue `updated_at` (PR `updated_at` without an issue), PR `head_sha`, run marker of `head_sha` | any CI run not `completed`, no runs (no alerts request is made) |
| Branch CI (`branch_ci_status`) | run marker of the branch | any run not `completed` |
| PR feedback | issue `updated_at` (PR `updated_at` without an issue), PR `updated_at` | any section `unavailable` |
| Label events | issue `updated_at` | — |
| Branch lookup (found / not found / ambiguous) | issue `updated_at` | — |

`OpenPullRequest` carries `title`, `html_url`, `assignees` and `requested_reviewers` (user logins, pending requests only); the keys are optional, so read them with `.get()` defaults. `PullRequestCache.open_prs()` returns all open PRs of the repo from the snapshot, with no per-PR request.

Run markers come from one repo-wide listing of the newest 100 workflow runs (2 requests per snapshot, only when CI, alerts or branch CI is asked for). A re-run on the same commit is seen once the snapshot is re-fetched (≤ 60 s protection); a head whose runs are not among those listed falls back to the max age.

A relabel bumps the issue's `updated_at` and so invalidates every entry for that issue. Creating a branch with `create_remote_branch_for_issue` deletes its branch-lookup entry. The cached `mergeable_state` is reliable for conflict detection (`dirty`) only. `mergeable_state`, `ci_status`, `alerts` and `feedback` accept `issue=None` for a PR without an issue; such entries are not invalidated by a relabel. One entry per PR slot: calls with and without the issue replace each other's entry. `PullRequestCache.load(manager, bypass_prs=frozenset({N}))` re-fetches every slot of PR N for that run and replaces its stored entries with the new final results; a non-empty `bypass_prs` also re-fetches the open-PR snapshot within the 60 s protection.

### What stays live

`set_status` and label transitions; `create_plan` prerequisites; `fix_conflict` mergeability polling; CI wait loops in `check_branch_status` / `create_pr`; all MCP server tools, except the label lists of `github_label_list` and `github_issue_set_status`.

### Concurrency

`save()` runs reload → merge → write under a lock on a `<cache file>.lock` sidecar (`run_locked`). Entries fetched this run overwrite those on disk; everything else on disk is kept; a PR in `bypass_prs` keeps only this run's entries. Deleted entries are not resurrected. A lock not free within 5 s skips the save with a warning.

## Structured Logging

The server provides flexible logging options:

- Standard human-readable logs to console
- Structured JSON logs to file (default: `project_dir/logs/mcp_workspace_{timestamp}.log` or custom path with `--log-file`)
- Function call tracking with parameters, timing, and results
- Automatic error context capture
- Configurable log levels (DEBUG, INFO, WARNING, ERROR, CRITICAL)
- Use `--console-only` to disable file logging

## Reference Projects

Reference projects allow you to provide AI assistants with read-only *file* access to additional codebases or directories for context and reference. This feature enables the LLM to browse and read files from multiple projects while keeping file writes restricted to the main project directory. A reference project with a configured repository URL can also be reached through the GitHub tools — see [Cross-Repo GitHub Access](#cross-repo-github-access).

### Features

- **Read-only file access**: Reference project *files* can only be browsed and read from, never modified. `copy_reference_files` writes copies into the workspace, never into the reference project. Their GitHub issues are a separate matter — see [Cross-Repo GitHub Access](#cross-repo-github-access)
- **Multiple projects**: Configure multiple reference projects simultaneously
- **Auto-discovery**: LLM can discover available reference projects
- **Upstream content**: A git reference project is read at its `origin/<default>` branch, auto-fetched, whatever state its local working tree is in — see [Reading at origin/\<default\>](docs/reference-projects.md#reading-at-origindefault). `copy_reference_files` takes a `ref` to read any branch, tag or commit in the reference clone instead
- **Copying files**: `copy_reference_files` writes reference files into the workspace as a checkout would — see [Copying files into the workspace](docs/reference-projects.md#copying-files-into-the-workspace)
- **Security**: Paths are confined to the reference project; `.git` and `..` are refused. At the ref only tracked content exists; the local gitignore rules and `.mcp-file-access` apply only when the local folder is read
- **Flexible paths**: Supports both relative and absolute paths

### Configuration

Use the `--reference-project` argument to add reference projects, as `name=<name>,path=<dir>[,url=<repo url>]`:

```bash
# Single reference project
mcp-workspace --project-dir ./my-project --reference-project name=docs,path=./documentation

# Multiple reference projects
mcp-workspace --project-dir ./my-project \
  --reference-project name=docs,path=./documentation \
  --reference-project name=examples,path=/home/user/examples \
  --reference-project name=libs,path=../shared-libraries

# With a repository URL: cloned to path on first use if missing; enables the GitHub tools
mcp-workspace --project-dir /path/to/main/project \
  --reference-project name=utils,path=/usr/local/utils,url=https://github.com/org/utils

# Fetch every 5 minutes instead of 15 (0 = never fetch automatically)
mcp-workspace --project-dir ./my-project \
  --reference-project name=docs,path=./documentation \
  --reference-fetch-interval-minutes 5
```

### More

[docs/reference-projects.md](docs/reference-projects.md) covers:

- [Reading at origin/\<default\>](docs/reference-projects.md#reading-at-origindefault): which ref is read, auto-fetch, the notes added on a failed fetch or local fallback, tracked-only content
- Known limitations, auto-rename of duplicate names, startup validation, use cases and security notes

## Library use (tool specs)

The same tools the MCP server exposes are available to non-MCP callers (e.g. a LangChain agent) as framework-neutral `ToolSpec`s via `mcp_workspace.toolset.tool_specs`, without importing `mcp`. See [docs/LIBRARY_USE.md](docs/LIBRARY_USE.md) for arguments, `ToolSpec` fields, groups, and the TLS note for library callers.

## Integration Options

This server can be integrated with different Claude interfaces. Each requires a specific configuration.

## Claude Desktop App Integration

The Claude Desktop app can also use this file system server.

### Configuration Steps for Claude Desktop

1. **Locate the Claude Desktop configuration file**:
   - Windows: `%APPDATA%\Claude\claude_desktop_config.json`
   - macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`

2. **Add the MCP server configuration** (create the file if it doesn't exist):

```json
{
  "mcpServers": {
    "filesystem": {
      "command": "mcp-workspace",
      "args": [
        "--project-dir",
        "C:\\path\\to\\your\\specific\\project",
        "--reference-project",
        "name=docs,path=C:\\path\\to\\documentation",
        "--reference-project",
        "name=examples,path=C:\\path\\to\\examples",
        "--log-level",
        "INFO"
      ]
    }
  }
}
```

3. **Configuration notes**:
   - The `mcp-workspace` command should be available in your PATH after installation
   - You must specify an explicit project directory path in `--project-dir`
   - Replace the project directory path with your actual project path
   - The project directory should be the folder you want Claude to access

4. **Restart the Claude Desktop app** to apply changes

### Troubleshooting Claude Desktop Integration

- Check logs at: `%APPDATA%\Claude\logs` (Windows) or `~/Library/Application Support/Claude/logs` (macOS)
- Verify the `mcp-workspace` command is available in your PATH (run `mcp-workspace --help` to test)
- Ensure the specified project directory exists and is accessible
- Verify all paths in your configuration are correct

## Contributing

For development setup, testing, and contribution guidelines, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Available Tools

The server exposes the following MCP tools:

| Operation | Description | Example Prompt |
|-----------|-------------|----------------|
| `list_directory` | Lists files and directories in the project directory | "List all files in the src directory" |
| `read_file` | Reads the contents of a file | "Show me the contents of main.js" |
| `save_file` | Creates or overwrites files atomically; keeps existing line endings | "Create a new file called app.js" |
| `append_file` | Adds content to existing files; keeps existing line endings | "Add a function to utils.js" |
| `delete_this_file` | Removes files from the filesystem | "Delete the temporary.txt file" |
| `delete_directory` | Deletes a directory (empty, or a whole tree with recursive) | "Delete the pr_info directory and its contents" |
| `edit_file` | Makes selective edits using exact string matching; keeps existing line endings | "Fix the bug in the fetch function" |
| `replace_in_files` | Regex find and replace across the files matching a glob, line by line; previews unless `dry_run=False` — see [Replace in Files](#replace-in-files) (modifies files) | "Rename `old_name` to `new_name` in all Python files" |
| `move_file` | Moves or renames files/directories (git-aware: uses git mv for tracked files, else filesystem move) | "Rename config.js to settings.js" |
| `search_files` | Searches file contents by regex and/or finds files by glob | "Find where retries are configured" |
| `get_reference_projects` | Lists available reference projects | "What reference projects are available?" |
| `list_reference_directory` | Lists files in a reference project at `origin/<default>` | "List files in the docs reference project" |
| `read_reference_file` | Reads files from reference projects at `origin/<default>` | "Show me the README from the examples project" |
| `copy_reference_files` | Copies reference-project files into the workspace as `git checkout` would write them, applies and stages the executable bit; `dry_run` shows a diff, `ref` reads another commit — see [Copy Reference Files](#copy-reference-files) (modifies workspace files and the index) | "Copy the CI workflow from the template project" |
| `github_issue_view` | Shows a GitHub issue with its comments, its PRs and how it was closed, and `Blocked by:` / `Blocking:` lines for native dependency links; `body_file` saves the raw body for read-modify-write | "Show me issue 12 in the mcp-config project" |
| `github_issue_list` | Lists GitHub issues with optional filters; `blocked` filters on native dependency links only, not the `blocked` label | "List the open issues assigned to me" |
| `github_pr_view` | Shows a GitHub pull request with its reviews and comments | "Show me pull request 42" |
| `github_search` | Searches issues and pull requests in one repository; `is:blocked`, `is:blocking`, `blocked-by:` and `blocking:` use GitHub's advanced search | "Find issues mentioning the reference cache" |
| `github_label_list` | Lists the labels defined in a repository, from a 24 h label cache shared across sessions; output ends with a `Label cache last updated …` footer, and `refresh_labels=True` reloads the cache | "What labels does this repo use?" |
| `github_issue_create` | Creates a GitHub issue; the body can come from a project file (`body_file`) | "Open an issue for the failing import check" |
| `github_issue_edit` | Edits a GitHub issue's title, body, labels, state or assignees (add/remove); the body can come from a project file (`body_file`) | "Retitle issue 12" |
| `github_issue_set_status` | Sets an issue's workflow `status-*` label, replacing any other status label — see [Set Issue Status](#set-issue-status) | "Move issue 42 to status-05:plan-ready" |
| `github_subissue_add` | Links an issue as a sub-issue of another; the reported count is approximate (use `github_subissue_list` for the exact set) | "Make issue 43 a sub-issue of 42" |
| `github_subissue_list` | Lists an issue's sub-issues; marks open sub-issues that have open blockers; `order="work"` ranks open sub-issues by work order (blocks, chain length, critical path) | "What are the sub-issues of issue 42?" |
| `github_subissue_remove` | Unlinks a sub-issue from its parent; the reported count is approximate (use `github_subissue_list` for the exact set) | "Detach issue 43 from its parent" |
| `github_issue_blocked_by_add` | Marks an issue as blocked by another (same repo, workspace or reference project); to mark A as blocking B, call it with (B, A) | "Mark issue 43 as blocked by 42" |
| `github_issue_blocked_by_remove` | Removes a "blocked by" link from an issue (blocker in the same repo, workspace or reference project); to stop A blocking B, call it with (B, A) | "Issue 43 is no longer blocked by 42" |
| `github_issue_comment` | Adds a comment to a GitHub issue; the body can come from a project file (`body_file`) | "Comment on issue 12 with the repro steps" |
| `github_pr_create` | Creates a GitHub pull request; the body can come from a project file (`body_file`) | "Open a PR for this branch" |
| `search_reference_files` | Searches file contents or finds files in a reference project at `origin/<default>` | "Find where the docs project configures logging" |
| `git` | Runs a read-only git command (log, diff, status, show, branch, ...); with `reference_name`, auto-fetches like the reference tools — see [Git](#git) | "Show the last five commits" |
| `git_branch` | Switches to a branch, or creates one from HEAD or a local/`origin/` base; `update=True` fetches origin first and fast-forwards the branch (modifies the repository) | "Switch to main and update it from origin" |
| `git_branch_delete` | Force-deletes a local branch only if its tip is on GitHub; never the current or default branch, never the remote branch (modifies the repository) | "Delete the merged branch 42-fix-login" |
| `git_commit` | Commits the given paths or all changes; a staged mode change, e.g. `+x`, is kept; no amend, no hook bypass (modifies the repository) | "Commit my changes to src/" |
| `git_push` | Pushes the current branch to `origin` with `-u`; refused on the default branch (modifies the remote) | "Push this branch" |
| `git_push_force` | Force-pushes the current branch with `--force-with-lease --force-if-includes` after a rebase; refused on the default branch (modifies the remote) | "Force-push the rebased branch" |
| `check_file_size` | Reports files whose line count exceeds a threshold; `show_allowlisted=True` lists allowlisted files with their sizes | "Which files in this project are too long?" |
| `check_branch_status` | Reports CI, PR, rebase, task tracker and issue status of the current branch; with `issue`, an issue or PR number (and `reference_name`), checks its branch from GitHub, also when not checked out | "Is issue 42's branch ready to merge?" |

`github_issue_view` lists PRs linked by `Closes #N` (into the default branch) or by hand, and this repository's PRs whose branch is named after the issue (`<N>-…`, `…/<N>-…`). Older GitHub Enterprise Server versions whose GraphQL schema lacks these fields get `PR: unknown (lookup failed)`. Where the schema lacks `blockedBy` or `subIssues`, the combined GraphQL query fails: `github_issue_view` then shows PR, linked branches and blockers as `unknown (lookup failed)`, and `github_subissue_list` returns an error. The GitHub tools and `get_base_branch` run in threads, so a slow GitHub call does not block the other tools; writes run in the order sent, and a view sent with a write may show the state before it — see [Architecture](docs/ARCHITECTURE.md).

### Tool Details

#### List Directory
- Returns a list of file and directory names
- Applies the same access rules as the other file tools: gitignored entries are left out unless `.mcp-file-access` exposes them, and an ignored directory is refused unless the [walk scope](docs/file-access.md#access-rules-mcp-file-access) reaches it
- File lines whose access differs from the default end in ` (read-only)`, ` (read-only, not committed)` (gitignored, exposed read-only) or ` (read-write, not committed)`; strip the suffix before passing the path on. Collapsed `dir/ (N files)` lines and `dirs_only` output are unmarked, and no line is labelled while `.mcp-file-access` is invalid
- When `.mcp-file-access` is invalid, the first line is a `WARNING: .mcp-file-access is invalid (…)` line, outside the line cap
- `.git` folders are excluded

#### Read File
- Parameters:
  - `file_path` (string): Path to the file to read (relative to project directory)
  - `start_line` (integer, optional): First line to return (1-based, inclusive). Must be provided together with `end_line`.
  - `end_line` (integer, optional): Last line to return (1-based, inclusive). Must be provided together with `start_line`.
  - `with_line_numbers` (boolean, optional): Prefix each line with its line number. Defaults to `True` when a line range is specified, `False` for full reads.
- Returns the content of the file as a string

#### Save File
- Parameters:
  - `file_path` (string): Path to the file to write to
  - `content` (string): Content to write to the file
- Returns a boolean indicating success

#### Append File
- Parameters:
  - `file_path` (string): Path to the file to append to
  - `content` (string): Content to append to the file
- Returns a boolean indicating success
- Note: The file must already exist; use `save_file` to create new files

#### Delete This File
- Parameters: `file_path` (string): Path to the file to delete
- Returns a boolean indicating success
- Note: This operation is irreversible and will permanently remove the file

#### Delete Directory
Deletes a directory within the project directory.

**Parameters:**
- `dir_path` (string): Path to the directory to delete (relative to project)
- `recursive` (boolean, optional): Delete the whole tree when `True` (default: `False`)

**Features:**
- Deletes an **empty** directory by default (`recursive=False`)
- `recursive=True` deletes the whole tree, including its contents (via `shutil.rmtree`)
- Handles **directories only** - use `delete_this_file` for files
- Idempotent: deleting a missing directory returns a message, not an error
- Refuses to delete the project root
- Enforces `.gitignore` on the top-level path; a recursive delete still removes individually-gitignored **children** (e.g. nested `__pycache__/`)
- Refused as a whole, deleting nothing, when any file in the tree — including inside ignored subdirectories — is read-only by `.mcp-file-access`
- Returns the list of deleted paths (capped at 20 entries with a summary line)

#### Edit File
Makes precise edits to files using exact string matching. This tool is designed for reliability and predictability.

**Parameters:**
- `file_path` (string): File to edit (relative to project directory)
- `edits` (array): List of edit operations, each containing:
  - `old_text` (string): Exact text to find and replace (must match exactly)
  - `new_text` (string): Replacement text
- `dry_run` (boolean, optional): Preview changes without applying (default: False)
- `options` (object, optional): Formatting settings
  - `preserve_indentation` (boolean, default: False): Apply indentation from old_text to new_text

**Key Characteristics:**
- **Exact string matching only** - The `old_text` must match exactly (case-sensitive, whitespace-sensitive)
- **No fuzzy or partial matching** - For maximum reliability and predictability
- **First occurrence replacement** - Only replaces the first match of each `old_text` pattern
- **Sequential processing** - Edits are applied in order, with each edit seeing the results of previous edits
- **Already-applied detection** - Automatically detects when edits are already applied (no-op optimization)
- **Git-style diff output** - Shows exactly what changed in unified diff format
- **Clear error reporting** - Specific messages when text patterns are not found

**Examples:**
```python
# Basic text replacement
edit_file("config.py", [
    {"old_text": "DEBUG = False", "new_text": "DEBUG = True"}
])

# Multiple edits in one operation
edit_file("app.py", [
    {"old_text": "def old_function():", "new_text": "def new_function():"},
    {"old_text": "old_function()", "new_text": "new_function()"}
])

# Preview changes without applying
edit_file("code.py", edits, dry_run=True)

# With indentation preservation
edit_file("indented.py", [
    {"old_text": "    old_code()", "new_text": "new_code()"}
], options={"preserve_indentation": True})
```

**Important Notes:**
- The text in `old_text` must match exactly - including spacing, capitalization, and line breaks
- Use `\n` for line breaks in multi-line replacements
- If `old_text` appears multiple times, only the first occurrence is replaced
- Consider using `dry_run=True` to preview changes before applying them

#### Replace in Files
Regex find and replace across the files matching a glob.

**Parameters:**
- `pattern` (string): Python regular expression, matched within each line
- `replacement` (string): Replacement template; may refer to groups (`\1`, `\g<name>`). Double a backslash that is meant literally
- `glob` (string): Files to work on, with the same semantics as in `search_files`
- `dry_run` (boolean, optional): Preview without writing (default: `True`)
- `expected_count` (integer, optional): Number of matched places expected; a real run with another number writes nothing

**Example:**
```python
replace_in_files(r"old_(name)", r"new_\1", "src/**/*.py")
# Preview, nothing written: 3 matches in 2 files
# src/app.py     2
# src/utils.py   1
# Samples:
#   src/app.py:4
#   - old_name = load()
#   + new_name = load()
#   src/utils.py:9
#   - return old_name
#   + return new_name
# To write: dry_run=false, expected_count=3

replace_in_files(r"old_(name)", r"new_\1", "src/**/*.py", dry_run=False, expected_count=3)
# Replaced 3 matches, 2 files changed
# src/app.py     2
# src/utils.py   1
```

**Matching:**
- Line by line: no replacement across lines; a line can be emptied but not removed
- The line break is not part of the line; a line break in `replacement` is written as the file's main ending
- An invalid regex is an error, and any empty match refuses the call
- `expected_count` counts matched places, `search_files` counts matching lines

**Files:**
- Symlinks, files that are not UTF-8 and files that cannot be read are skipped and listed
- A real run is refused, writing nothing, when a file with matches may not be written
- A failed write restores all files; a killed process can leave a partial result
- A real run marks changed files that `git diff` does not show

#### Move File
Moves or renames files and directories within the project directory. Automatically preserves git history when applicable.

**Parameters:**
- `source_path` (string): Source file/directory path (relative to project)
- `destination_path` (string): Destination path (relative to project)

**Returns:** Boolean (true for success)

**Features:**
- Automatically creates parent directories if they don't exist
- Preserves git history when moving tracked files (uses git mv internally)
- A gitignored destination always gets a plain filesystem move, so a tracked file moved there (e.g. into `.scratch/`) ends up untracked
- Falls back to filesystem operations if git is unavailable
- Works for both files and directories
- Simple, clear error messages for LLMs

**Examples:**
```python
# Rename a file
move_file("old_name.py", "new_name.py")

# Move a file to a different directory
move_file("src/temp.py", "archive/temp.py")

# Rename a directory
move_file("old_folder", "new_folder")

# Move with automatic parent directory creation
move_file("file.txt", "new_dir/sub_dir/file.txt")  # Creates new_dir/sub_dir if needed
```

**Error Handling:**
- Returns simplified error messages suitable for AI assistants:
  - "File not found" - when source doesn't exist
  - "Destination already exists" - when target path is occupied
  - "Permission denied" - for access issues
  - "Invalid path" - for security violations
  - "Move operation failed" - for unexpected errors
- Access refusals are returned unsimplified, and nothing is moved:
  - `No write access to '<path>' (…)` - the source or destination path of any file in the moved tree is read-only by `.mcp-file-access`
  - `Move refused: '<src>' contains files hidden by .gitignore rules that would become accessible at '<dest>'` - a file hidden at its source would not be hidden at its destination (e.g. `src/app/` holding an ignored `.env` moved into `.scratch/`). The message names no file. The destination is judged by the rules before the move, so a file hidden only by a `.gitignore` inside the moved tree also refuses the move

#### Get Reference Projects
Discovery tool for LLMs to find available reference projects.

**Parameters:** None

**Returns:** Dictionary containing:
- `count`: Number of available projects
- `projects`: List of `{"name": ..., "url": ...}` objects. `url` is the configured repository URL — a project with `url: null` still works with the reference file tools, but not with the GitHub tools.
- `usage`: Instructions for next steps

**Example:**
```python
get_reference_projects()
# Returns: {
#   "count": 3,
#   "projects": [{"name": "docs", "url": "https://github.com/org/docs"}, ...],
#   "usage": "Pass a name as reference_name to the reference file tools, git(), the GitHub read tools and check_branch_status (with issue); copy_reference_files copies its files into the workspace; issues can also be created, edited and commented on"
# }
```

**Use Cases:**
- LLM discovers what reference projects are available
- Initial exploration of additional codebases
- Dynamic selection of reference projects to browse

#### List Reference Directory
Lists the files of a reference project at its `origin/<default>` branch (see [Reading at origin/\<default\>](docs/reference-projects.md#reading-at-origindefault)).

**Parameters:**
- `reference_name` (string): Name of the reference project

**Returns:** List of file paths. The last entry may be a note instead of a path, only when the fetch failed or the repository has no usable origin default branch

**Examples:**
```python
# List root directory of reference project (shows subdirectories)
list_reference_directory("docs")

# Then read files from subdirectories using read_reference_file
read_reference_file("examples", "src/components/Button.tsx")
```

**Features:**
- At the ref: every tracked file, symlinks and submodules excepted; untracked and gitignored local files are absent
- Local folder (not a git repository, or no usable origin default branch): gitignore filtering and `.mcp-file-access` as for the main project; an invalid `.mcp-file-access` puts a `WARNING:` line first
- Local folder: gitignored files exposed by that project's `.mcp-file-access` end in ` (not committed)`; strip the suffix before passing the path to `read_reference_file`. No other label is shown, since every reference file is read-only
- Excludes .git directories
- Returns forward-slash relative paths within the reference project
- Validates reference project exists

#### Read Reference File
Reads the contents of a file from a reference project at its `origin/<default>` branch (see [Reading at origin/\<default\>](docs/reference-projects.md#reading-at-origindefault)).

**Parameters:**
- `reference_name` (string): Name of the reference project
- `file_path` (string): Path to the file within the reference project (relative to reference project root)
- `start_line` (integer, optional): First line to return (1-based, inclusive). Must be provided together with `end_line`.
- `end_line` (integer, optional): Last line to return (1-based, inclusive). Must be provided together with `start_line`.
- `with_line_numbers` (boolean, optional): Prefix each line with its line number. Defaults to `True` when a line range is specified, `False` for full reads.

**Returns:** String containing the file contents; a note line follows only when the fetch failed or the repository has no usable origin default branch

**Examples:**
```python
# Read README from docs reference project
read_reference_file("docs", "README.md")

# Read source file from examples project
read_reference_file("examples", "src/app.py")

# Read specific lines with line numbers
read_reference_file("examples", "src/app.py", start_line=10, end_line=20)

# Read config file
read_reference_file("config", "settings/production.yml")
```

**Features:**
- Read-only access (no modification possible)
- At the ref: tracked content only, paths checked lexically (`..` and `.git` refused); a missing file's error names the ref and short SHA
- Local folder: same path validation as main project files, including the `.git` and `.gitignore` rules
- Supports any text-based file format
- Returns raw file contents as string

**Error Handling:**
- "Reference project not found" - when reference_name doesn't exist
- "File not found" - when file doesn't exist in reference project
- "Invalid path" - for security violations or path traversal attempts
- "Permission denied" - for access issues

#### Copy Reference Files
Copies files from a reference project into the workspace with the bytes `git checkout` of the workspace would write. Modifies workspace files and, under `core.fileMode=false`, the index. Details: [Copying files into the workspace](docs/reference-projects.md#copying-files-into-the-workspace).

**Parameters:**
- `reference_name` (string): Name of the reference project
- `files` (list): `{"source": ..., "destination": ...}` items — a path in the reference project and a workspace path
- `dry_run` (boolean, optional): Write nothing; report each outcome and a diff for each differing file
- `overwrite` (boolean, optional): Replace a destination whose content or mode differs
- `ref` (string, optional): Branch, tag or commit SHA in the reference clone; defaults to `origin/<default>`

#### Cross-Repo GitHub Access
The GitHub tools that take an optional `reference_name` act on the workspace repository without it, and on the named reference project with it. Issues, pull requests, searches and labels can be read there; issues can also be created, edited, commented on and have their workflow status changed.

**Features:**
- The repository is resolved from the reference project's configured URL — no clone is performed, so a URL-only reference project works
- Only names listed by `get_reference_projects()` are accepted; arbitrary `owner/repo` strings are not
- Any GitHub tool without a `reference_name` parameter targets the workspace repository
- The general issue tools reject workflow `status-*` labels, for every repository; `github_issue_set_status` changes status on any configured repository, workspace or reference
- A status change can start workflow automation in the target repository

**Error Handling:** returned as `"Error: ..."` strings rather than raised:
- `"Error: Reference project '<name>' not found"` - when the name is not a reference project
- `"Error: Reference project '<name>' has no URL configured"` - when the reference project has no repository URL

#### Set Issue Status
Sets the workflow status label of a GitHub issue. This writes to GitHub.

**Parameters:**
- `number` (integer): Issue number
- `status` (string): Target status label, e.g. `"status-05:plan-ready"`
- `from_status` (string, optional): Guard — the status is changed only if the issue's sole current status label is this one; otherwise nothing is written and the actual status is reported
- `reference_name` (string, optional): Reference project whose repository holds the issue; defaults to the workspace repository
- `refresh_labels` (boolean, optional): Reload the label cache from GitHub before validating

**Features:**
- `status` and `from_status` must be full `status-*` label names that already exist in the target repository, matched case-insensitively. An unknown name returns `Label "<name>" not found` with the available status labels and the label cache footer; list them with `github_label_list(search="status-")`
- Every other `status-*` label on the issue is removed; other labels are kept. Setting the status the issue already has is a no-op
- Pull requests are rejected. Closed issues are allowed; the result notes that the issue is closed
- Valid labels come from the shared 24 h label cache (see [GitHub caches](#github-caches)); pass `refresh_labels=True` when a newly created label is reported as not found
- After a successful change, the issue's labels are also written to the coordinator issue cache (`<owner_repo>.issues.json`), so mcp-coder sees the new status without waiting for a refetch
- No status label can be removed without setting another one

**Returns:** The old and new status (`<none>` when there was none) with the resulting `Labels:` line, a no-op or guard message, or an `"Error: ..."` string

#### Check File Size
Reports files whose line count exceeds a threshold.

**Parameters:**
- `max_lines` (integer, optional): Line threshold. Falls back to the server's `--file-size-limit` flag, then to `600`

**Features:**
- Counts lines in every UTF-8 file under the project directory — all file types, tracked or not — excluding `.git/` and anything the gitignore rules match, including files `.mcp-file-access` exposes
- Files listed in `.large-files-allowlist` (one path per line, `#` comments allowed) are exempt; entries are matched as exact paths, not globs
- Allowlist entries are reported as stale when the file no longer exceeds the threshold, and also when it is missing, binary/non-UTF-8, or matched by `.gitignore` — for example after a rename or a typo in the entry
- The violations list and the stale-entries list are each capped at 50 with a `showing X of Y` notice; the caps are internal and there is no parameter to lift them

#### Git
Runs a read-only git command on the workspace, or with `reference_name` on a reference project. Flags are checked against a per-command allowlist (see [SECURITY.md](SECURITY.md#intended-restrictions)).

**Features:**
- With `reference_name`, `origin` is fetched first when the last fetch is older than `--reference-fetch-interval-minutes`, as for the reference file tools. A failed fetch adds a trailing `[reference <name>: fetch failed (<reason>)]` line
- `git log` pickaxe: `-S<text>` finds commits that change the number of occurrences of a string, `-G<regex>` commits whose diff matches a regex. The value must be attached (`-SLINKED_VIA_PR`); a separate `-S`, `LINKED_VIA_PR` is refused. `--pickaxe-regex` and `--pickaxe-all` are accepted
- `git show <ref>:<path>` prints a file at any ref, e.g. a reference project's file on another branch
- `git describe` names the nearest tag of a commit: `describe --tags --long <sha>` → `<tag>-<n>-g<sha>`. `--tags` includes lightweight tags, `--always` falls back to a short SHA, `--match`/`--exclude` filter tags. `--dirty` and `--broken` are not available. Reflog: `log -g` (or `--walk-reflogs`), e.g. `log -g --oneline -n 8` for `git reflog -8`, `log -g origin/main` for a remote-tracking ref after a fetch. There is no `reflog` command

## Security Features

- All paths are normalized and validated to ensure they remain within the project directory; path traversal is prevented for both main project and reference projects
- Reference projects are read at `origin/<default>` (or, for `copy_reference_files`, at a given `ref` in the clone) with lexical path checks (tracked content only), or as a local folder with the same path validation and gitignore rules
- Paths made read-only by `.mcp-file-access` refuse every write tool; see [Access rules](#access-rules-mcp-file-access)
- The `git` tool checks flags, paths and remotes before running git; see [SECURITY.md](SECURITY.md#intended-restrictions)
- Files are written atomically to prevent data corruption
- Delete operations are restricted to the project directory for safety
- Reference project *files* are strictly read-only to prevent accidental modifications; `copy_reference_files` writes only workspace destinations, under the same access rules as `save_file`

Report vulnerabilities as described in [SECURITY.md](SECURITY.md).

### MCP Configuration Management Tool

For easy configuration and installation of this MCP server, you can use the **mcp-config** development tool. This CLI tool simplifies the process of managing MCP server configurations across multiple clients (Claude Desktop, VS Code, etc.).

#### Installation

```bash
# Install mcp-config
pip install git+https://github.com/MarcusJellinghaus/mcp-config.git
```

#### Quick Setup

```bash
# Setup for Claude Desktop with automatic configuration
mcp-config setup mcp-workspace "Filesystem Server" --project-dir /path/to/your/project

# Setup with reference projects
mcp-config setup mcp-workspace "Filesystem Server" \
  --project-dir /path/to/your/project \
  --reference-project name=docs,path=/path/to/documentation \
  --reference-project name=examples,path=/path/to/examples

# Setup with custom log configuration
mcp-config setup mcp-workspace "Filesystem Server" \
  --project-dir /path/to/your/project \
  --reference-project name=utils,path=/shared/utilities \
  --log-level DEBUG \
  --log-file /custom/path/server.log
```

**Learn more:** [mcp-config on GitHub](https://github.com/MarcusJellinghaus/mcp-config)

This tool eliminates the manual configuration steps and reduces setup errors by handling path resolution, environment detection, and client-specific configuration formats automatically.



## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

The MIT License is a permissive license that allows reuse with minimal restrictions. It permits use, copying, modification, and distribution with proper attribution.

## Links

- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
- [MCP Tools Py](https://github.com/MarcusJellinghaus/mcp-tools-py)
- [MCP Configuration Tool](https://github.com/MarcusJellinghaus/mcp-config)
- [Cline MCP Servers Documentation](https://docs.cline.bot/mcp-servers/configuring-mcp-servers)
- [Cline Extension for VSCode](https://github.com/saoudrizwan/claude-dev)
- [Model Context Protocol Documentation](https://modelcontextprotocol.io/)
