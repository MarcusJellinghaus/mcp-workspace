# Step 2 — reflog via `log -g` / `--walk-reflogs`, with credential scrub

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_2.md`). Step 1 is already committed. Implement Step 2 only. Use TDD: write the tests below first and see them fail, then implement. Run `run_format_code`, then pylint, pytest (`extra_args=["-n", "auto"]`), mypy, ruff, tach, lint-imports, and `check_file_size(max_lines=750)`. All must pass. Then make exactly one commit.

## WHERE

- `src/mcp_workspace/git_operations/arg_validation.py`
- `src/mcp_workspace/git_operations/read_operations.py`
- `src/mcp_workspace/toolset/git.py`
- `tests/git_operations/test_arg_validation.py`
- `tests/git_operations/test_arg_validation_clusters.py`
- `tests/git_operations/test_read_describe_reflog.py` (extend)

## Tests first

### `tests/git_operations/test_arg_validation.py`

In `TestValidateArgsLogAllowed`, add:

```python
@pytest.mark.parametrize("flag", ["-g", "--walk-reflogs"])
def test_reflog_walk(self, flag: str) -> None:
    validate_args("log", [flag, "--oneline", "-n", "8"])
```

### `tests/git_operations/test_arg_validation_clusters.py`

In `test_other_subcommands_refused`, add `"reflog"` to the parametrize list.

### `tests/git_operations/test_read_describe_reflog.py` (extend)

1. `test_log_walks_reflog`
   - Parametrized over `flag` in `["-g", "--walk-reflogs"]`; fixture `git_repo_with_commit`.
   - Setup: two `commit_files` commits.
   - Call: `out = git("log", project_dir, args=[flag, "--oneline", "-n", "8"])`.
   - Assert: `"HEAD@{0}" in out` and `"HEAD@{1}" in out`.
2. `test_log_walks_remote_tracking_reflog`
   - Fixture `git_repo_with_remote`.
   - Setup: `repo.git.push("origin", "main")`.
   - Call: `out = git("log", project_dir, args=["-g", "--oneline", "origin/main"])`.
   - Assert: `"@{0}" in out`.
3. `test_log_g_scrubs_url_credentials`
   - Fixture `git_repo_with_commit`.
   - Setup: `commit_files(repo, {"a.txt": "a"}, "pull https://user:token@host/r")`. The reflog subject becomes `commit: pull https://user:token@host/r`.
   - Control: `assert "user:token@" in repo.git.log("-g", "--format=%gs")`. If this control fails, write one line to `pr_info/.blocked.txt` and stop.
   - Call: `out = git("log", project_dir, args=["-g", "--format=%gs"])`.
   - Assert: `"token" not in out` and `"https://host/r" in out`.

## WHAT / HOW

### `arg_validation.py`

Add `"-g"` and `"--walk-reflogs"` to `LOG_ALLOWED_FLAGS`. Nothing else changes: a standalone `-g` passes the existing short-flag check, and `-G` stays separate.

### `read_operations.py::git_log`

Insert the following after the `if not output: return "No commits found."` block and before `if search:`:

```python
    if "-g" in safe_args or "--walk-reflogs" in safe_args:
        output = scrub_credentials(output)
```

`scrub_credentials` is already imported. Do not add a separate constant or helper.

### `read_operations.py::git` (text only, no new lines)

- Docstring: "Credentials embedded in URLs are removed from ``fetch`` and ``ls_remote`` output …" → "… removed from ``fetch``, ``ls_remote`` and ``log -g`` output …". Re-wrap as needed and keep the line count.
- Comment above the `try`: "Other commands' output is file content and history, left unchanged." → "``log -g`` is scrubbed in git_log; other output is left unchanged." Keep it on one line.

### `toolset/git.py`

In the `command` description, change `check_ignore).` to `check_ignore; reflog: use log -g).`

## ALGORITHM

```
git_log(args):
    validate args (now allows -g / --walk-reflogs)
    output = run git log
    if empty → "No commits found."
    if -g or --walk-reflogs in args → output = scrub_credentials(output)
    if search → filter; return truncate(output)
```

## DATA

Output is unchanged in shape: git's `log -g` text, for example `<sha> HEAD@{0}: commit: msg`, with `user:pass@` removed from URLs. Plain `log` output is not scrubbed.

## Precondition

If `read_operations.py` is over 750 lines after `run_format_code`, write one line to `pr_info/.blocked.txt` and stop.
