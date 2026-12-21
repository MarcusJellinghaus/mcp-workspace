## About this repo

`mcp-workspace` is an MCP server providing workspace file operations (read, write, edit, list, search) and read-only file access to reference projects (whose GitHub issues are writable — see below), plus `copy_reference_files` to copy reference files into the workspace. Source code is in `src/mcp_workspace/`, tests in `tests/`. Python 3.11+ required.

## MCP Tools — mandatory

**Do NOT use native Claude Code file tools** (`Read`, `Write`, `Edit`, `Glob`, `Grep`, `Bash`) for any operation that has an MCP equivalent. Always use the `mcp__mcp-workspace__*` tools instead. This applies to all file reading, writing, editing, searching, listing, and git operations.

**Justify any native tool.** Before Read, Write, Edit, Glob, Grep, or Bash, say in chat, on two lines:

- *What it does* — one sentence.
- *Why MCP doesn't* — which tool you'd have used, and what stops it.

If you can't name the gap, use the MCP tool. Exempt: the approved commands under Git operations.

**Protected files** (`.mcp*.json`, `.claude/settings*.json`, `.mcp-file-access`): MCP refuses writes to them by design. Stop and ask the user to edit the file — a refusal is not a gap, so never fall back to Edit/Write, Bash or PowerShell.

**No session scratchpad.** MCP tools can't write outside the project. Temporary files go in `.scratch/`. Other sessions may share this folder: name your files by issue or topic, and delete only the files you wrote (`delete_this_file`) or a `.scratch/` subfolder you created (`delete_directory(<subfolder>, recursive=True)`) — never `.scratch/` itself. The user deletes `.scratch/` by hand, when no session runs in this folder. Exception to the clean-up: `.scratch/logs/` (analysis logs, `/epic_run` journals) is kept. No session deletes anything there.

### Tool mapping

| Task | MCP tool |
|------|----------|
| Read file | `mcp__mcp-workspace__read_file` |
| Edit file | `mcp__mcp-workspace__edit_file` |
| Write file | `mcp__mcp-workspace__save_file` |
| Append to file | `mcp__mcp-workspace__append_file` |
| Delete file | `mcp__mcp-workspace__delete_this_file` |
| Delete directory | `mcp__mcp-workspace__delete_directory` |
| Move file | `mcp__mcp-workspace__move_file` |
| List directory | `mcp__mcp-workspace__list_directory` |
| Search files | `mcp__mcp-workspace__search_files` |
| Search reference files | `mcp__mcp-workspace__search_reference_files` |
| Read reference project | `mcp__mcp-workspace__read_reference_file` |
| List reference dir | `mcp__mcp-workspace__list_reference_directory` |
| Get reference projects | `mcp__mcp-workspace__get_reference_projects` |
| Copy files from a reference project | `mcp__mcp-workspace__copy_reference_files` |
| Run pytest | `mcp__mcp-tools-py__run_pytest_check` |
| Run pylint | `mcp__mcp-tools-py__run_pylint_check` |
| Run mypy | `mcp__mcp-tools-py__run_mypy_check` |
| Run vulture | `mcp__mcp-tools-py__run_vulture_check` |
| Run lint-imports | `mcp__mcp-tools-py__run_lint_imports_check` |
| Run ruff check | `mcp__mcp-tools-py__run_ruff_check` |
| Run ruff fix | `mcp__mcp-tools-py__run_ruff_fix` |
| Run bandit | `mcp__mcp-tools-py__run_bandit_check` |
| Run tach | `mcp__mcp-tools-py__run_tach_check` |
| Run deptry | `mcp__mcp-tools-py__run_deptry_check` |
| Format code (project's configured formatter) | `mcp__mcp-tools-py__run_format_code` |
| Check a Python semantic before claiming it | scratch probe — see [Scratch probes](#scratch-probes) |
| Get library source of installed deps (never `python -c "__file__"` + cat site-packages) | `mcp__mcp-tools-py__get_library_source` |
| Search installed deps / stdlib source | `mcp__mcp-tools-py__search_library_files` |
| Refactoring | `mcp__mcp-tools-py__move_symbol`, `move_module`, `rename_symbol`, `list_symbols`, `find_references` |
| Git (read-only) | `mcp__mcp-workspace__git` |
| Create / switch / update branch | `mcp__mcp-workspace__git_branch` |
| Delete local branch | `mcp__mcp-workspace__git_branch_delete` |
| Commit | `mcp__mcp-workspace__git_commit` |
| Push | `mcp__mcp-workspace__git_push` |
| Force push after rebase | `mcp__mcp-workspace__git_push_force` |
| Get base branch | `mcp__mcp-workspace__get_base_branch` |
| Check file size | `mcp__mcp-workspace__check_file_size` |
| Check branch status | `mcp__mcp-workspace__check_branch_status` |
| List GitHub issues | `mcp__mcp-workspace__github_issue_list` |
| View GitHub issue | `mcp__mcp-workspace__github_issue_view` |
| View GitHub PR | `mcp__mcp-workspace__github_pr_view` |
| Search GitHub | `mcp__mcp-workspace__github_search` |
| Create GitHub issue | `mcp__mcp-workspace__github_issue_create` |
| Edit GitHub issue | `mcp__mcp-workspace__github_issue_edit` |
| Set issue workflow status | `mcp__mcp-workspace__github_issue_set_status` |
| Comment on GitHub issue | `mcp__mcp-workspace__github_issue_comment` |
| Reply to inline PR review comment | `mcp__mcp-workspace__github_review_comment_reply` |
| Resolve inline PR review thread | `mcp__mcp-workspace__github_review_thread_resolve` |
| Link a sub-issue | `mcp__mcp-workspace__github_subissue_add` |
| List sub-issues | `mcp__mcp-workspace__github_subissue_list` |
| Unlink a sub-issue | `mcp__mcp-workspace__github_subissue_remove` |
| Add a "blocked by" link | `mcp__mcp-workspace__github_issue_blocked_by_add` |
| Remove a "blocked by" link | `mcp__mcp-workspace__github_issue_blocked_by_remove` |
| Create GitHub PR | `mcp__mcp-workspace__github_pr_create` |
| List GitHub labels | `mcp__mcp-workspace__github_label_list` |

**`git_commit`:** always pass `paths`, never `all=True` — `all` is `git add -A`, which commits every untracked file that isn't gitignored (stray downloads, notes, files other sessions left behind).

Sibling repos are readable in full via the reference tools, `git` with `reference_name`, and the GitHub read tools with `reference_name` (`get_reference_projects` lists them). Their issues are also writable with `reference_name` — create, edit and comment. Check there before asking about another repo. That is the only cross-repo route; for repos that aren't reference projects, stop and report.

## Code quality checks

After making code changes, run:

```
mcp__mcp-tools-py__run_mypy_check
mcp__mcp-tools-py__run_ruff_check
mcp__mcp-tools-py__run_pytest_check
```

All must pass. Never call `ruff` directly.

**Pylint:** runs in CI only, on every push — not per change, and not in the local check gates (`implement_final`, `mcp-coder rebase`). Run `mcp__mcp-tools-py__run_pylint_check` only when CI reports a pylint finding, or when the issue or the user asks for it. A check list in a plan step or tracker sub-task does not count as asking.

**Pytest:** while working, run the changed modules' unit and `git_integration` tests; run the unit suite once before you finish. `github_integration` only for GitHub API changes. Use `markers=` (not `-m`) and relative paths (an absolute one runs the whole suite). `addopts` sets `-n auto` and `--tb=short`.

```python
# Changed module: unit tests, then the same path with markers=["git_integration"]
mcp__mcp-tools-py__run_pytest_check(markers=["not git_integration and not github_integration"], extra_args=["tests/toolset/test_git_commit.py"])
# Unit suite
mcp__mcp-tools-py__run_pytest_check(markers=["not git_integration and not github_integration"])
```

Markers: `git_integration`, `github_integration`, `performance`, registered in `pyproject.toml`. A new integration marker ends in `integration` and goes into the filter above, this line, the `unit-tests` job in `ci.yml`, `GROUP_MARKERS` in `tests/_guards.py` and `tests/README.md`; one that needs an external service also goes into `external-markers` in `pyproject.toml`.

**Performance tests:** only when startup or performance-sensitive code changes, serially: `run_pytest_check(markers=["performance"], extra_args=["-n", "0"])`.

Debugging: add `"-v", "-s"` to extra_args.

## Scratch probes

Don't assert Python behaviour you haven't run. Probe it:

```python
mcp__mcp-workspace__save_file(".scratch/test_probe_<issue or topic>.py", ...)
mcp__mcp-tools-py__run_pytest_check(extra_args=["-p", "no:cacheprovider", ".scratch/test_probe_<issue or topic>.py"])
```

A path argument scopes the run, so a probe costs seconds. Delete your probe file when done (`delete_this_file`); CI blocks any PR carrying one. `.scratch/` is gitignored; `.mcp-file-access` makes it read-write for the MCP file tools, and it is never committed.

Never use `python -c` via Bash. If you reason instead of running, label the conclusion analytical.

## Git operations

**Prefer MCP tools** for read-only git operations: `mcp__mcp-workspace__git` (commands: see its description). No permission prompts.

**Compact diff:** `mcp__mcp-workspace__git` with command `"diff"` includes compact diff by default — detects moved code, collapses unchanged blocks. Use `compact=False` for raw output.

**Allowed commands via Bash tool.** These have no MCP equivalent — use Bash directly. Skills that instruct bash commands (e.g. `git rebase`) must also use Bash.

```
git add / rebase / push --force-with-lease (rebase conflict resolution: git add <file> + git rebase --continue)
```

**Status labels:** `github_issue_create` and `github_issue_edit` reject `status-*` labels; use `mcp__mcp-workspace__github_issue_set_status` to change issue workflow status (`from_status` guards the current status; `reference_name` for reference projects).

**Privileged agents:** `commit-pusher`, `issue-updater`, `issue-approver` and `epic-run-operator` each carry a frontmatter `PreToolUse` hook that allows their extra tools without a prompt — `git_commit` and `git_push` for `commit-pusher`, `github_issue_edit` for `issue-updater`, `github_issue_set_status` for `issue-approver`, `Bash` (only `mcp-coder gh-tool merge-pr <N>`, optionally with `--repo`, redirected to its log file), `git_branch`, `git_branch_delete` and `github_issue_set_status` for `epic-run-operator` (a hook script). No `bypassPermissions`. Frontmatter hooks are skipped in untrusted folders and under `-p` → there the tools prompt (interactive) or are denied (`-p`). That is an ergonomics device, not access control — any session can launch them. Only `epic-run-operator` has `Bash`, limited by its hook script to one command. Rationale and limits: `docs/repository-setup/agent-permissions.md` in the mcp-coder repository.

**Before every commit:** run `mcp__mcp-tools-py__run_format_code`, then commit with `mcp__mcp-workspace__git_commit`.

**Bash discipline:** no `cd` prefix, no `git -C` — commands already run in the project directory. Don't chain approved with unapproved commands. Run them separately.

**Commit messages:** standard format. See Writing style for length. No attribution footers.

## Jenkins builds

- Follow one issue's builds live until something needs a look: `/jenkins_watch <issue>` (runs `tools/jenkins_watch.sh --output …` in the background; a Monitor on `tools/jenkins_watch_follow.sh` reports each new build and status change in the chat; logs go to `.scratch/jenkins_watch_<issue or all>_<date>/`, deleted when the watch ends).
- The watcher is a copy of mcp_coder's `tools/jenkins_watch*`; `jenkins_watch.sh` runs it with the tool env's Python (`MCP_CODER_VENV_PATH`), which has mcp-coder. Its tests stay in mcp_coder.

## Shared Libraries

This project uses **mcp-coder-utils** (`mcp-coder-utils` reference project) for shared utilities:

| Module | Import |
|--------|--------|
| Logging | `from mcp_coder_utils.log_utils import setup_logging, log_function_call` |

**Rules:**
- Browse the source via `mcp-coder-utils` reference project before reimplementing anything
- Never create local workarounds — file issues/feature requests at [mcp-coder-utils](https://github.com/MarcusJellinghaus/mcp-coder-utils) instead

## Writing style

Before sending, cut any sentence that doesn't tell the reader something new or change what they do next — chat, commits, PRs, docs, comments, skill output alike. No pleasantries, no hedging, no filler opens or closes; hedge only when the uncertainty changes the action. Stay readable: short clauses or arrow chains over dense paragraphs; lead with the outcome.

Don't restate investigation the tool calls already show (file reads, searches, test runs). In chat, give the conclusion and the decision points only — not a narrated walkthrough of how you got there.

**Chat answers: short and plain.** Aim for one screen.
- First line answers the question asked, in plain words.
- Explain *what it does* and *why it matters*, not where it lives. File paths, line numbers, function names and contract IDs only when I need them to act.
- One recommendation, not a menu. Options only when the choice is really mine — at most three, one line each.
- A three-line example beats a table or a paragraph.
- Detail goes into the issue, plan or file, not the chat.
- Before sending: would someone who hasn't seen the code follow it? If not, cut and simplify.

Code comments and docstrings, tests included, say what the code does and why it must stay that way — not what changed or which issue changed it; that belongs in the commit message.

## Progress during loops

Repeating the same action across 3+ items (e.g. files, issues, repos) → one short line per item as it completes, not just a final summary.

## Asking questions

Never use the AskUserQuestion tool. Ask questions as plain text in the chat.

## Obsidian knowledge base

Shared knowledge base across my repos (`obsidian-dev-wiki`), via the `obsidian-wiki` MCP server.

**Read at the start of non-trivial work:** `Home.md` (index), the `Repos/<current repo>.md` note, and any `Processes/` or `Technologies/` note matching the task. If a process note covers the task, follow it rather than improvising.

**Write only what passes all three tests:**

- *durable* — still true in 6 months (not status, versions, or task state)
- *general* — applies beyond the one issue that produced it
- *homeless* — no better place already exists

Existing homes, check before writing: code and docstrings; the repo's `docs/`; CLAUDE.md for how-I-work rules; the GitHub issue for a single defect's root cause; git history for what changed when.

**Always write to `Field Notes/`**, for Marcus to promote. Only edit `Repos/`, `Processes/`, `Plans/` or `Technologies/` when Marcus explicitly asks for it. If an existing note already covers the topic, name it in the Field Note (`Promote into [[Note Name]]`) instead of editing that note. Follow `Conventions.md` for frontmatter and naming.

## MCP server issues

Alert immediately if MCP tools are not accessible — this blocks all work.
