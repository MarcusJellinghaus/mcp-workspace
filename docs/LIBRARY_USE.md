# Library use (tool specs)

The same tools the MCP server exposes are available to non-MCP callers (e.g. a LangChain agent) as framework-neutral `ToolSpec`s, bound to a project directory you pass in:

```python
from pathlib import Path
from mcp_workspace.toolset import tool_specs

specs = tool_specs(Path("/path/to/project"), read_max_lines=2000)
tools = {s.name: s for s in specs}
tools["read_file"].fn("README.md")
```

`mcp_workspace.toolset` does not import `mcp`. The MCP server registers these same specs (`mcp_workspace.server.create_server`), so there is one tool list.

## Arguments

`project_dir` is required. The keyword arguments match the [command-line flags](../README.md#command-line-arguments):

| Argument | Default | CLI flag |
|---|---|---|
| `reference_projects` | `None` (no reference projects) | `--reference-project` |
| `read_max_lines` | `DEFAULT_READ_MAX_LINES` (2000); `None` or `0` = no limit | `--read-max-lines` |
| `file_size_limit` | `None` (built-in 600) | `--file-size-limit` |
| `fail_on_reviews` | `False` | `--fail-on-reviews` |
| `enforce_base_branch_format` | `True` | `--enforce-base-branch-format` |
| `reference_fetch_interval_minutes` | `DEFAULT_REFERENCE_FETCH_INTERVAL_MINUTES` (15); `0` = auto-fetch off; negative → `ValueError` | `--reference-fetch-interval-minutes` |

## `ToolSpec` fields

- `name`: tool name, as in [Groups](#groups)
- `description`: tool description
- `fn`: the callable; sync or async
- `args_model`: pydantic model of the parameters, with their descriptions
- `group`: one of the groups below
- `read_only`: `True` for tools that only read. Exception: `github_issue_view` with `body_file` writes one project file (`save_file` path rules).

Library consumers have no client allowlist, so filter on `spec.read_only` to exclude the git-write and GitHub-write tools, `replace_in_files`, which can rewrite many workspace files in one call, and `copy_reference_files`, which writes and stages workspace files.

## Threads and the GitHub write lock

`fn` of the `workspace.github` tools and `get_base_branch` is synchronous. Only the MCP server (`FastMCPSink`) runs them in threads and serialises the GitHub write tools (`read_only=False`) with one lock, so they run one at a time in the order sent. A library caller that runs these tools concurrently must do the same; the specs add no thread or lock of their own.

## Stop after a connection failure

`mcp_workspace.github_operations._client` provides `enable_connection_stop(client, stop=None) -> ConnectionStop`. It attaches a `ConnectionStop` flag to a client from `build_github_client`; after the first requests `ConnectionError` or `Timeout`, every later request on that client raises `ConnectionSkipped` (a `requests.ConnectionError` subclass) without being sent. Pass the same `stop` to several clients to stop them together. It is opt-in per call: clients without it send every request, so a reused client must not keep a stop beyond the call that enabled it. `RetryError`, HTTP and permission errors do not set the flag.

## Groups

| Group | Tools | `read_only` |
|---|---|---|
| `workspace.read` | `read_file`, `list_directory`, `search_files` | yes |
| `workspace.write` | `save_file`, `edit_file`, `append_file`, `replace_in_files` | no |
| `workspace.delete` | `delete_this_file`, `delete_directory` | no |
| `workspace.move` | `move_file` | no |
| `workspace.git` | `git` | yes |
| `workspace.git` | `git_branch`, `git_branch_delete`, `git_commit`, `git_push`, `git_push_force` | no |
| `workspace.github` | `github_issue_view`, `github_issue_list`, `github_pr_view`, `github_search`, `github_label_list`, `github_subissue_list` | yes |
| `workspace.github` | `github_issue_create`, `github_issue_edit`, `github_issue_set_status`, `github_subissue_add`, `github_subissue_remove`, `github_issue_blocked_by_add`, `github_issue_blocked_by_remove`, `github_issue_comment`, `github_review_comment_reply`, `github_review_thread_resolve`, `github_pr_create` | no |
| `workspace.checks` | `check_file_size`, `check_branch_status`, `get_base_branch` | yes |
| `workspace.reference` | `get_reference_projects`, `read_reference_file`, `list_reference_directory`, `search_reference_files` | yes |
| `workspace.reference` | `copy_reference_files` | no |

## TLS and global state

- `tool_specs` has no global side effects. The `mcp-workspace` entry point activates the OS trust store (`truststore`) and labels [GitHub traffic log](../README.md#github-traffic-log) lines with its command name. The traffic log itself follows `config.toml` for library callers too, with an empty command field. Library callers that enable `workspace.github`, `workspace.checks` or `workspace.git` must set up TLS and network access themselves; `workspace.git` pushes, runs `ls-remote`, fetches `origin` for `git_branch(update=True)`, and `git_branch_delete` calls the GitHub API; `git` with `reference_name` fetches that reference project's `origin`. `workspace.reference` clones missing reference projects and, by default, runs `git fetch origin` over the network before reading (`reference_fetch_interval_minutes=0` turns the fetch off); `copy_reference_files` also fetches once, ahead of the interval, when its `ref` is not found (never when the fetch is off). `copy_reference_files` writes workspace files and takes the same file locks and `git_write_lock` as the write and git write tools. `workspace.read` and `workspace.write` need no network.
- Settings, file locks and the `git_write_lock` belong to one `tool_specs(...)` call; two calls never share them. `git_write_lock` serialises the git write tools, so a `git_commit` and a `git_push` issued together run in order. Reference-project clone locks, the clone-failure cache and the fetch throttle (fetch locks and last-fetch records) also belong to one `tool_specs(...)` call, keyed by reference name; there are no module globals to reset.
