"""Read-only git operations: log, diff, status, merge-base, and more.

Thin wrappers around GitPython that validate arguments against
security allowlists, inject safety flags, and apply output
filtering/truncation.  The unified :func:`git` dispatcher routes
to all 13 supported sub-commands.
"""

import logging
from pathlib import Path

from git.exc import GitCommandError

from mcp_workspace.utils.url_credentials import scrub_credentials

from .arg_validation import (
    _REMOTE_COMMANDS,
    _SUPPORTS_PATHSPEC,
    command_name_hint,
    split_args_pathspec,
    validate_args,
    validate_branch_has_read_flag,
    validate_path_args,
    validate_remote_args,
)
from .compact_diffs import render_compact_diff
from .core import run_git_text, safe_repo_context
from .output_filtering import (
    filter_content_output,
    filter_diff_output,
    filter_log_output,
    truncate_output,
)

logger = logging.getLogger(__name__)

# Hardcoded safety flags — defense-in-depth against external program execution
_SAFETY_FLAGS: list[str] = ["--no-ext-diff", "--no-textconv"]

# Diff flags that produce summary output instead of (or alongside) a patch.
# When used *without* -p/--patch, compact rendering must be skipped because
# parse_diff() collects nothing before the first "diff --git" marker.
_NON_PATCH_FLAGS: frozenset[str] = frozenset(
    {
        "--stat",
        "--shortstat",
        "--numstat",
        "--name-only",
        "--name-status",
        "--no-patch",
    }
)


def _run_simple_command(
    git_method: str,
    project_dir: Path,
    command: str,
    args: list[str],
    pathspec: list[str] | None,
    max_lines: int,
    no_output_message: str = "No output.",
    use_safety_flags: bool = True,
) -> str:
    """Run a simple git command with validation, safety flags, and truncation.

    Generic helper for commands that follow the validate→execute→truncate
    pattern (fetch, rev_parse, describe, ls_tree, ls_files, ls_remote).

    Args:
        git_method: GitPython method name (e.g. ``"fetch"``, ``"ls_tree"``).
        project_dir: Path to the git repository.
        command: Git sub-command name for allowlist lookup.
        args: CLI arguments (validated against allowlist).
        pathspec: Optional file paths appended after ``--``.
        max_lines: Maximum output lines before truncation.
        no_output_message: Message returned when output is empty.
        use_safety_flags: Inject ``--no-ext-diff --no-textconv`` flags.

    Returns:
        Command output (truncated) or *no_output_message*.

    Raises:
        ValueError: If any flag in *args* is not in the allowlist.
    """
    args, pathspec = split_args_pathspec(command, args, pathspec)
    validate_args(command, args)
    validate_path_args(command, args, pathspec)

    cmd_args = (list(_SAFETY_FLAGS) if use_safety_flags else []) + args
    if pathspec:
        cmd_args += ["--"] + pathspec

    with safe_repo_context(project_dir) as repo:
        if command in _REMOTE_COMMANDS:
            remote_names = {remote.name for remote in repo.remotes}
            validate_remote_args(command, args, remote_names)
        output: str = run_git_text(repo, git_method, *cmd_args)

    if not output:
        return no_output_message

    return truncate_output(output, max_lines)


def git_log(
    project_dir: Path,
    args: list[str] | None = None,
    pathspec: list[str] | None = None,
    search: str | None = None,
    max_lines: int = 50,
) -> str:
    """Run ``git log`` with validated arguments.

    Args:
        project_dir: Path to the git repository.
        args: Optional CLI flags (validated against allowlist).
        pathspec: Optional file paths to restrict log scope.
        search: Optional regex to filter output (case-insensitive).
        max_lines: Maximum output lines before truncation.

    Returns:
        Filtered/truncated log output, or a descriptive message.

    Raises:
        ValueError: If any flag in *args* is not in the allowlist.
        GitCommandError: If ``git log`` fails for a reason other than an
            empty repository.
    """
    safe_args = args or []
    safe_args, pathspec = split_args_pathspec("log", safe_args, pathspec)
    validate_args("log", safe_args)
    validate_path_args("log", safe_args, pathspec)

    cmd_args = list(_SAFETY_FLAGS) + safe_args
    if pathspec:
        cmd_args += ["--"] + pathspec

    with safe_repo_context(project_dir) as repo:
        try:
            output: str = run_git_text(repo, "log", *cmd_args)
        except GitCommandError as exc:
            if "does not have any commits yet" in str(exc):
                return "No commits found."
            raise

    if not output:
        return "No commits found."

    if "-g" in safe_args or "--walk-reflogs" in safe_args:
        output = scrub_credentials(output)

    if search:
        output = filter_log_output(output, search)

    return truncate_output(output, max_lines)


def git_diff(
    project_dir: Path,
    args: list[str] | None = None,
    pathspec: list[str] | None = None,
    search: str | None = None,
    context: int = 3,
    max_lines: int = 100,
    compact: bool = True,
) -> str:
    """Run ``git diff`` with validated arguments.

    Args:
        project_dir: Path to the git repository.
        args: Optional CLI flags (validated against allowlist).
        pathspec: Optional file paths to restrict diff scope.
        search: Optional regex to filter output (case-insensitive).
        context: Lines of context around search matches.
        max_lines: Maximum output lines before truncation.
        compact: If True, apply compact diff rendering (default).

    Returns:
        Filtered/truncated diff output, or a descriptive message.

    Raises:
        ValueError: If any flag in *args* is not in the allowlist.
    """
    user_args = args or []
    user_args, pathspec = split_args_pathspec("diff", user_args, pathspec)
    validate_args("diff", user_args)
    validate_path_args("diff", user_args, pathspec)

    # When non-patch-only flags (e.g. --stat, --numstat) are present without
    # -p/--patch, bypass the compact path: parse_diff() returns [] for such
    # output and the patch-portion split would discard everything.
    has_non_patch = any(
        a in _NON_PATCH_FLAGS or a.split("=", 1)[0] in _NON_PATCH_FLAGS
        for a in user_args
    )
    has_patch = "-p" in user_args or "--patch" in user_args
    if has_non_patch and not has_patch:
        compact = False

    with safe_repo_context(project_dir) as repo:
        if compact:
            # Strip color-related args; --color-words is incompatible with
            # ANSI-based move detection used by compact mode.
            final_args = [a for a in user_args if not a.startswith("--color")]
            # Inject move/copy detection flags
            final_args = ["-M", "-C90%"] + final_args
            base_args = list(_SAFETY_FLAGS) + final_args
            if pathspec:
                base_args += ["--"] + pathspec

            plain: str = run_git_text(repo, "diff", *base_args)
            if not plain:
                return "No changes found"

            # Split the raw output at the first "diff --git" marker so that
            # any prefix (e.g. --stat block) is preserved unchanged and only
            # the patch portion is fed to the compactor.
            idx = plain.find("diff --git")
            if idx >= 0:
                prefix = plain[:idx].rstrip("\n")
                patch_portion = plain[idx:]
            else:
                prefix = plain
                patch_portion = ""

            if not patch_portion:
                output = prefix
            else:
                ansi: str = run_git_text(
                    repo,
                    "diff",
                    "--color=always",
                    "--color-moved=dimmed-zebra",
                    *base_args,
                )
                compacted = render_compact_diff(patch_portion, ansi)
                if not compacted:
                    compacted = patch_portion

                # Header reflects only the patch portion's line counts.
                patch_count = len(patch_portion.splitlines())
                compact_count = len(compacted.splitlines())
                if compact_count < patch_count:
                    pct = round((1 - compact_count / patch_count) * 100)
                    suppressed = patch_count - compact_count
                    header = (
                        f"# Compact diff: {patch_count} → {compact_count} lines "
                        f"({pct}% reduction, {suppressed} lines suppressed)"
                    )
                    compacted = header + "\n" + compacted

                output = prefix + "\n" + compacted if prefix else compacted
        else:
            cmd_args = list(_SAFETY_FLAGS) + user_args
            if pathspec:
                cmd_args += ["--"] + pathspec
            output = run_git_text(repo, "diff", *cmd_args)

    if not output:
        return "No changes found"

    if search:
        output = filter_diff_output(output, search, context)

    return truncate_output(output, max_lines)


def git_status(
    project_dir: Path,
    args: list[str] | None = None,
    max_lines: int = 200,
    pathspec: list[str] | None = None,
) -> str:
    """Run ``git status`` with validated arguments.

    Args:
        project_dir: Path to the git repository.
        args: Optional CLI flags (validated against allowlist).
        max_lines: Maximum output lines before truncation.
        pathspec: Optional file paths to restrict scope.

    Returns:
        Status output, or a descriptive message if clean.

    Raises:
        ValueError: If any flag in *args* is not in the allowlist.
    """
    safe_args = args or []
    safe_args, pathspec = split_args_pathspec("status", safe_args, pathspec)
    validate_args("status", safe_args)
    validate_path_args("status", safe_args, pathspec)

    cmd_args = list(safe_args)
    if pathspec:
        cmd_args += ["--"] + pathspec

    with safe_repo_context(project_dir) as repo:
        output: str = run_git_text(repo, "status", *cmd_args)

    if not output:
        return "No changes found"

    return truncate_output(output, max_lines)


def git_merge_base(
    project_dir: Path,
    args: list[str] | None = None,
) -> str:
    """Run ``git merge-base`` with validated arguments.

    Args:
        project_dir: Path to the git repository.
        args: Optional CLI flags and refs (validated against allowlist).

    Returns:
        Merge-base SHA, ``"true"``/``"false"`` for ``--is-ancestor``,
        or a descriptive message.

    Raises:
        ValueError: If any flag in *args* is not in the allowlist.
        GitCommandError: If ``git merge-base`` fails, except the
            ``--is-ancestor`` "not an ancestor" case (exit code 1).
    """
    safe_args = args or []
    validate_args("merge_base", safe_args)

    with safe_repo_context(project_dir) as repo:
        try:
            output: str = run_git_text(repo, "merge_base", *safe_args)
        except GitCommandError as exc:
            # --is-ancestor: exit code 1 means "not ancestor"
            if "--is-ancestor" in safe_args and exc.status == 1:
                return "false"
            raise

    # --is-ancestor with exit code 0 means "is ancestor" (no stdout)
    if "--is-ancestor" in safe_args:
        return "true"

    if not output:
        return "No common ancestor found"

    return output


def git_show(
    project_dir: Path,
    args: list[str] | None = None,
    pathspec: list[str] | None = None,
    search: str | None = None,
    context: int = 3,
    max_lines: int = 100,
    compact: bool = True,
) -> str:
    """Run ``git show`` with validated arguments.

    Supports compact diff rendering (like ``git_diff``) by default.
    When a colon pattern is detected (e.g. ``HEAD:file.txt``), compact
    rendering is skipped because the output is file content, not a diff.

    Args:
        project_dir: Path to the git repository.
        args: Optional CLI flags (validated against allowlist).
        pathspec: Optional file paths to restrict scope.
        search: Optional regex to filter output (case-insensitive).
        context: Lines of context around search matches.
        max_lines: Maximum output lines before truncation.
        compact: If True, apply compact diff rendering (default).

    Returns:
        Filtered/truncated show output, or a descriptive message.

    Raises:
        ValueError: If any flag in *args* is not in the allowlist.
    """
    user_args = args or []
    user_args, pathspec = split_args_pathspec("show", user_args, pathspec)
    validate_args("show", user_args)
    validate_path_args("show", user_args, pathspec)

    # Detect colon pattern (e.g. HEAD:README.md) — file content, not diff
    has_colon = any(":" in a and not a.startswith("-") for a in user_args)

    # When non-patch-only flags (e.g. --stat, --no-patch) are present without
    # -p/--patch, bypass the compact path: parse_diff() returns [] for such
    # output and the patch-portion split would discard everything.
    has_non_patch = any(
        a in _NON_PATCH_FLAGS or a.split("=", 1)[0] in _NON_PATCH_FLAGS
        for a in user_args
    )
    has_patch = "-p" in user_args or "--patch" in user_args
    if has_non_patch and not has_patch:
        compact = False

    with safe_repo_context(project_dir) as repo:
        if compact and not has_colon:
            final_args = [a for a in user_args if not a.startswith("--color")]
            final_args = ["-M", "-C90%"] + final_args
            base_args = list(_SAFETY_FLAGS) + final_args
            if pathspec:
                base_args += ["--"] + pathspec

            plain: str = run_git_text(repo, "show", *base_args)
            if not plain:
                return "No output."

            # Split the raw output at the first "diff --git" marker so that
            # any prefix (commit header, --stat block, --oneline/--format
            # output) is preserved unchanged and only the patch portion is
            # fed to the compactor.
            idx = plain.find("diff --git")
            if idx >= 0:
                prefix = plain[:idx].rstrip("\n")
                patch_portion = plain[idx:]
            else:
                prefix = plain
                patch_portion = ""

            if not patch_portion:
                output = prefix
            else:
                ansi: str = run_git_text(
                    repo,
                    "show",
                    "--color=always",
                    "--color-moved=dimmed-zebra",
                    *base_args,
                )
                compacted = render_compact_diff(patch_portion, ansi)
                if not compacted:
                    compacted = patch_portion

                # Header reflects only the patch portion's line counts; it
                # sits between the preserved prefix and the compacted body.
                patch_count = len(patch_portion.splitlines())
                compact_count = len(compacted.splitlines())
                if compact_count < patch_count:
                    pct = round((1 - compact_count / patch_count) * 100)
                    suppressed = patch_count - compact_count
                    header = (
                        f"# Compact diff: {patch_count} → {compact_count} lines "
                        f"({pct}% reduction, {suppressed} lines suppressed)"
                    )
                    compacted = header + "\n" + compacted

                output = prefix + "\n" + compacted if prefix else compacted
        else:
            cmd_args = list(_SAFETY_FLAGS) + user_args
            if pathspec:
                cmd_args += ["--"] + pathspec
            output = run_git_text(repo, "show", *cmd_args)

    if not output:
        return "No output."

    if search:
        if has_colon:
            output = filter_content_output(output, search, context)
        else:
            output = filter_diff_output(output, search, context)

    return truncate_output(output, max_lines)


def git_branch(
    project_dir: Path,
    args: list[str] | None = None,
    max_lines: int = 100,
) -> str:
    """Run ``git branch`` with validated arguments (read-only only).

    Requires at least one read-only flag to prevent accidental branch
    creation.

    Args:
        project_dir: Path to the git repository.
        args: Optional CLI flags (validated against allowlist).
        max_lines: Maximum output lines before truncation.

    Returns:
        Branch listing or current branch name.

    Raises:
        ValueError: If any flag is not allowed or no read-only flag present.
    """
    safe_args = args or []
    validate_args("branch", safe_args)
    validate_branch_has_read_flag(safe_args)

    with safe_repo_context(project_dir) as repo:
        output: str = run_git_text(repo, "branch", *safe_args)

    if not output:
        return "No branches found."

    return truncate_output(output, max_lines)


def git_check_ignore(
    project_dir: Path,
    args: list[str] | None = None,
    pathspec: list[str] | None = None,
    max_lines: int = 50,
) -> str:
    """Run ``git check-ignore`` with validated arguments.

    Reports which of the given paths are excluded by gitignore rules.

    Note: With ``--no-index``, tracked files are still checked against
    ignore rules (without it, tracked files always report as "not ignored").

    Args:
        project_dir: Path to the git repository.
        args: Optional CLI flags (validated against allowlist).
        pathspec: File paths to test (required — must be non-empty).
        max_lines: Maximum output lines before truncation.

    Returns:
        Newline-separated matching paths (or rule sources when ``-v``),
        or ``"No paths are ignored."`` when none match.

    Raises:
        ValueError: If ``pathspec`` is empty/None, or any flag in
            ``args`` is not in the allowlist.
        GitCommandError: If ``git check-ignore`` fails with an exit code
            other than 1 (which just means "no paths ignored").
    """
    if not pathspec:
        raise ValueError("git check_ignore requires at least one path in 'pathspec'")
    safe_args, split_pathspec = split_args_pathspec(
        "check_ignore", args or [], pathspec
    )
    validate_args("check_ignore", safe_args)
    validate_path_args("check_ignore", safe_args, split_pathspec)

    cmd_args = safe_args + ["--"] + (split_pathspec or [])

    with safe_repo_context(project_dir) as repo:
        try:
            output: str = run_git_text(repo, "check_ignore", *cmd_args)
        except GitCommandError as exc:
            if exc.status == 1:
                return "No paths are ignored."
            raise

    if not output:
        return "No paths are ignored."

    return truncate_output(output, max_lines)


# ---------------------------------------------------------------------------
# Unified git() dispatcher
# ---------------------------------------------------------------------------

_DEFAULT_MAX_LINES: dict[str, int] = {
    "log": 50,
    "diff": 100,
    "status": 200,
    "check_ignore": 50,
}

_SUPPORTS_SEARCH: frozenset[str] = frozenset({"log", "diff", "show"})
_SUPPORTS_COMPACT: frozenset[str] = frozenset({"diff", "show"})
_SUPPORTS_CONTEXT: frozenset[str] = frozenset({"diff", "show"})


def git(
    command: str,
    project_dir: Path,
    args: list[str] | None = None,
    pathspec: list[str] | None = None,
    search: str | None = None,
    context: int = 3,
    max_lines: int | None = None,
    compact: bool = True,
) -> str:
    """Unified dispatcher for read-only git commands.

    Routes *command* to the appropriate handler function, applying
    per-command ``max_lines`` defaults and generating soft warnings
    when non-default parameter values are passed for commands that
    do not support them.

    Args:
        command: Git sub-command name (e.g. ``"log"``, ``"diff"``).
        project_dir: Path to the git repository.
        args: Optional CLI flags (validated per command).
        pathspec: Optional file paths appended after ``--``.
        search: Optional regex to filter output.
        context: Lines of context around search matches.
        max_lines: Maximum output lines.  Per-command default when *None*.
        compact: If True, apply compact diff rendering where supported.

    Credentials embedded in URLs are removed from ``fetch``, ``ls_remote``
    and ``log -g`` output and from git error messages.

    Returns:
        Command output with optional warning prefix.

    Raises:
        ValueError: If *command* is not recognised, or git failed with an
            error message that contained credentials (scrubbed).
        GitCommandError: If git failed and its message held no credentials.
    """
    resolved_max_lines = (
        max_lines if max_lines is not None else _DEFAULT_MAX_LINES.get(command, 100)
    )
    safe_args = args  # keep None propagation to individual handlers
    list_args = args or []  # coerced to list for _run_simple_command

    # --- soft warnings for unsupported non-default params ----------------
    warnings: list[str] = []
    if not compact and command not in _SUPPORTS_COMPACT:
        warnings.append(
            f"⚠ 'compact' is not supported for git {command} and was ignored."
        )
    if context != 3 and command not in _SUPPORTS_CONTEXT:
        warnings.append(
            f"⚠ 'context' is not supported for git {command} and was ignored."
        )
    if search is not None and command not in _SUPPORTS_SEARCH:
        warnings.append(
            f"⚠ 'search' is not supported for git {command} and was ignored."
        )
    if pathspec is not None and command not in _SUPPORTS_PATHSPEC:
        warnings.append(
            f"⚠ 'pathspec' is not supported for git {command} and was ignored."
        )

    # --- dispatch --------------------------------------------------------
    handlers: dict[str, object] = {
        "log": lambda: git_log(
            project_dir, safe_args, pathspec, search, resolved_max_lines
        ),
        "diff": lambda: git_diff(
            project_dir,
            safe_args,
            pathspec,
            search,
            context,
            resolved_max_lines,
            compact,
        ),
        "status": lambda: git_status(
            project_dir, safe_args, resolved_max_lines, pathspec
        ),
        "merge_base": lambda: git_merge_base(project_dir, safe_args),
        "show": lambda: git_show(
            project_dir,
            safe_args,
            pathspec,
            search,
            context,
            resolved_max_lines,
            compact,
        ),
        "branch": lambda: git_branch(project_dir, safe_args, resolved_max_lines),
        "fetch": lambda: _run_simple_command(
            "fetch",
            project_dir,
            "fetch",
            list_args,
            None,
            resolved_max_lines,
            "Fetch complete (no output).",
            use_safety_flags=False,
        ),
        "rev_parse": lambda: _run_simple_command(
            "rev_parse",
            project_dir,
            "rev_parse",
            list_args,
            None,
            resolved_max_lines,
            use_safety_flags=False,
        ),
        "describe": lambda: _run_simple_command(
            "describe",
            project_dir,
            "describe",
            list_args,
            None,
            resolved_max_lines,
            use_safety_flags=False,
        ),
        "ls_tree": lambda: _run_simple_command(
            "ls_tree",
            project_dir,
            "ls_tree",
            list_args,
            pathspec,
            resolved_max_lines,
            use_safety_flags=False,
        ),
        "ls_files": lambda: _run_simple_command(
            "ls_files",
            project_dir,
            "ls_files",
            list_args,
            pathspec,
            resolved_max_lines,
            use_safety_flags=False,
        ),
        "ls_remote": lambda: _run_simple_command(
            "ls_remote",
            project_dir,
            "ls_remote",
            list_args,
            None,
            resolved_max_lines,
            use_safety_flags=False,
        ),
        "check_ignore": lambda: git_check_ignore(
            project_dir, safe_args, pathspec, resolved_max_lines
        ),
    }

    handler = handlers.get(command)
    if handler is None:
        raise ValueError(
            f"Unknown git command: '{command}'{command_name_hint(command)}"
        )

    # Remote URLs (ls_remote --get-url, fetch errors) can carry a token.
    # ``log -g`` is scrubbed in git_log; other output is left unchanged.
    scrubbed_error: str | None = None
    try:
        output: str = handler()  # type: ignore[operator]
        if command in _REMOTE_COMMANDS:
            output = scrub_credentials(output)
    except GitCommandError as exc:
        if scrub_credentials(str(exc)) == str(exc):
            raise
        scrubbed_error = scrub_credentials(str(exc))
    # Raised outside the except block so the unscrubbed error is not kept
    # as __context__.
    if scrubbed_error is not None:
        raise ValueError(scrubbed_error)

    if warnings:
        prefix = "\n".join(warnings) + "\n\n"
        return prefix + output

    return output
