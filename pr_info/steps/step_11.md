# Step 11 — Tool: `issue` and `reference_name` parameters

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_11.md`. Add `issue` and `reference_name` to the `check_branch_status` tool: validation, token check, reference resolution, current-branch read, target resolution and error rendering. No-argument calls must forward exactly as today. Keep GitHub/git imports lazy. Tests first, then code, update the schema snapshot, all checks, one commit.

## WHERE

- `src/mcp_workspace/toolset/checks.py`
- `tests/toolset/tool_schemas/check_branch_status.json` (add the two properties)
- New test: `tests/toolset/test_check_branch_status_target.py`

## WHAT

```python
async def check_branch_status(
    max_log_lines: ... = 300,
    ci_timeout: ... = 300,
    pr_timeout: ... = 0,
    fail_on_reviews: ... = None,
    issue: Annotated[int | None, Field(description=...)] = None,
    reference_name: Annotated[
        str | None, Field(description=reference_name_text("reads from"))
    ] = None,
) -> str: ...

async def _resolve_target(
    ctx: WorkspaceContext, issue: int, reference_name: str | None
) -> "BranchStatusTarget | str":
    """Resolved target, or the caller-facing error string."""
```

`issue` description: "Issue whose branch to check. The branch is taken from GitHub (its single linked branch, else the single open PR that closes it), never from a branch name. A branch other than the checked-out one is checked from GitHub only (task tracker not checked)."

Docstring of the tool: add one sentence on `issue` / remote mode.

## HOW

- `BranchStatusTarget` referenced at module level only under `TYPE_CHECKING`; all other new imports (`config`, `branch_queries`, `branch_status_target`, `GITHUB_TOKEN_HINT`) inside the function bodies.
- `ref_suffix`, `reference_name_text`, `api_error` from `toolset._github_common`; `reference_repo_url` from `toolset.reference`.
- `issue is None` and `reference_name is None` → the existing `async_poll_branch_status(ctx.project_dir, max_log_lines=…, ci_timeout=…, pr_timeout=…, fail_on_reviews=…)` call, unchanged (no `target` keyword).
- Validation order and texts (`suffix = ref_suffix(reference_name)`):
  1. `reference_name` set, `issue` None → `f"Error: reference_name requires issue (a reference project has no current branch){suffix}"`
  2. `issue <= 0` → `f"Error: invalid issue number: {issue}{suffix}"`
  3. `config.get_github_token() is None` → `f"Error: issue requires a GitHub token ({GITHUB_TOKEN_HINT}){suffix}"`
  4. `reference_repo_url(ctx, reference_name)` `ValueError` → `f"Error: {exc}"` (GitHub tools' text; names the project)
  5. resolution: `asyncio.to_thread(resolve_branch_status_target, ctx.project_dir, issue, current_branch=current, repo_url=repo_url)`; any exception → `api_error(exc, reference_name)` (rate-limit text or `Error: <message>`, plus suffix).
- Current branch: only when `repo_url is None`; `asyncio.to_thread(get_current_branch_name, ctx.project_dir)` in a broad `try` → `None` on failure (→ remote mode).
- Then `async_poll_branch_status(..., target=target)`.

## ALGORITHM

```
if issue is None and reference_name is None: return await poll(...)          # unchanged
if issue is None: return ref-without-issue error
result = await _resolve_target(ctx, issue, reference_name)
if isinstance(result, str): return result
return await poll(..., target=result)
```

## DATA

String output only.

## Tests (write first)

`tests/toolset/test_check_branch_status_target.py` (use the `tools` / context fixtures of `tests/test_server.py` and the reference-project setup used by existing reference GitHub tool tests; patch `mcp_workspace.checks.branch_status_polling.async_poll_branch_status`, `mcp_workspace.checks.branch_status_target.resolve_branch_status_target`, `mcp_workspace.config.get_github_token`, `mcp_workspace.git_operations.branch_queries.get_current_branch_name`):
- each error, one test each: `reference_name` without `issue`; `issue=0`; `issue=-1`; no token; unknown reference project; reference project without a URL; `TargetResolutionError("could not resolve issue #5: …")`; `TargetResolutionError("Issue #5 has no linked branch …")`; several candidates; only ignored candidates; `GitHubRateLimitError` → rate-limit text; with `reference_name` every case except the reference-project errors ends with ` in reference project '<name>'` (rate limit included).
- `issue=5` → resolver gets `current_branch` from `get_current_branch_name`, `repo_url=None`; poll gets `target=`.
- `issue=5, reference_name=R` → `get_current_branch_name` not called; `repo_url` = R's URL.
- `get_current_branch_name` raises → `current_branch=None`.
- No arguments → poll awaited with exactly today's arguments (no `target`).
- Existing `tests/toolset/test_toolset_imports.py` passes (lazy imports).

Update `tests/toolset/tool_schemas/check_branch_status.json`: add `issue` (`anyOf [integer, null]`, default null) and `reference_name` (`anyOf [string, null]`, default null), matching the generated schema with `description`/`title` stripped (run `test_tool_schema_snapshot.py` to see the exact expected JSON).

## Commit

`feat(toolset): check_branch_status issue and reference_name targets`
