"""Git commit operations for creating commits."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from git import Repo
from git.exc import GitCommandError, InvalidGitRepositoryError, NoSuchPathError

from .core import (
    GIT_SHORT_HASH_LENGTH,
    CommitResult,
    is_option_like,
    logger,
    run_git_raw,
    safe_repo_context,
    to_git_paths,
)
from .porcelain_parsers import parse_status_z
from .repository_status import has_staged_changes, is_git_repository

_SIGNING_KEYWORDS = ("gpg", "signing", "secret key", "signing failed")
_STDERR_LOG_LIMIT = 500
# git prints these on stdout (not stderr) when it refuses an empty commit
_NOTHING_TO_COMMIT_PHRASES = (
    "nothing to commit",
    "nothing added to commit",
    "no changes added to commit",
)
_NOTHING_TO_COMMIT = "Nothing to commit for the given paths"


def _classify_commit_failure(
    stderr: str,
) -> Literal["signing_failed", "commit_failed"]:
    """Classify a failed ``git commit`` by its stderr.

    Returns:
        ``"signing_failed"`` if stderr mentions signing, else ``"commit_failed"``.
    """
    stderr_lower = stderr.lower()
    if any(kw in stderr_lower for kw in _SIGNING_KEYWORDS):
        return "signing_failed"
    return "commit_failed"


def _commit_failure(
    error: str,
    category: Literal[
        "signing_failed", "commit_failed", "validation_failed", "nothing_to_commit"
    ],
    returncode: int | None = None,
    stderr: str | None = None,
) -> CommitResult:
    """Build a failed ``CommitResult`` for ``commit_paths``.

    Returns:
        CommitResult with ``success`` False and the given error details.
    """
    logger.debug("commit_paths failed: %s", error)
    return {
        "success": False,
        "commit_hash": None,
        "error": error,
        "error_category": category,
        "returncode": returncode,
        "stderr": stderr,
    }


def _base_tree(repo: Repo) -> tuple[str, bool] | CommitResult:
    """Resolve the tree the paths are compared against.

    Returns:
        ``("HEAD", False)``, or ``(<empty tree sha>, True)`` on an unborn
        HEAD; a ``commit_failed`` result if git fails.
    """
    rc, out, err = run_git_raw(
        repo, "rev_parse", "--verify", "-q", "HEAD", literal_paths=True
    )
    if rc == 0:
        return "HEAD", False
    # An unborn HEAD is rc 1 with no output; anything else is a real failure
    if rc == 1 and not out.strip() and not err.strip():
        rc, tree, err = run_git_raw(
            repo, "hash_object", "-t", "tree", "--stdin", literal_paths=True
        )
        if rc != 0:
            return _commit_failure(
                f"git hash-object failed: {err.strip()}", "commit_failed", rc, err
            )
        return tree.decode("ascii").strip(), True
    return _commit_failure(
        f"git rev-parse failed: {err.strip()}", "commit_failed", rc, err
    )


def _change_check(rc: int, err: str) -> CommitResult | None:
    """Apply the rc rule of a ``--quiet`` diff pre-check.

    Returns:
        None if rc is 1 (changes to commit); ``nothing_to_commit`` if rc
        is 0 (no git process failed, so no returncode/stderr);
        ``commit_failed`` for any other rc.
    """
    if rc == 1:
        return None
    if rc == 0:
        return _commit_failure(_NOTHING_TO_COMMIT, "nothing_to_commit")
    return _commit_failure(f"git diff failed: {err.strip()}", "commit_failed", rc, err)


def _run_commit(
    repo: Repo, args: list[str], env: dict[str, str] | None = None
) -> CommitResult:
    """Run ``git commit <args>`` and turn the outcome into a ``CommitResult``.

    A failure whose stdout carries git's nothing-to-commit wording is
    ``nothing_to_commit``. Any other failure's error text holds stderr
    followed by stdout (hooks and git's refusals often write to stdout);
    the ``stderr`` field and signing classification use stderr only.

    Args:
        repo: Repository to commit in
        args: Arguments after ``commit``
        env: Extra environment variables for the commit process

    Returns:
        CommitResult with the short hash of the new HEAD on success.
    """
    rc, out, err = run_git_raw(repo, "commit", *args, env=env, literal_paths=True)
    if rc != 0:
        stdout = out.decode("utf-8", "replace").strip()
        if any(phrase in stdout for phrase in _NOTHING_TO_COMMIT_PHRASES):
            return _commit_failure(_NOTHING_TO_COMMIT, "nothing_to_commit", rc, err)
        error = f"Git error creating commit: {err.strip()}"
        if stdout:
            error += f"\n{stdout}"
        return _commit_failure(error, _classify_commit_failure(err), rc, err)

    _, head, _ = run_git_raw(repo, "rev_parse", "HEAD")
    commit_hash = head.decode("ascii").strip()[:GIT_SHORT_HASH_LENGTH]
    logger.debug("Created commit %s", commit_hash)
    return {
        "success": True,
        "commit_hash": commit_hash,
        "error": None,
        "error_category": None,
        "returncode": rc,
        "stderr": err,
    }


def commit_staged_files(message: str, project_dir: Path) -> CommitResult:
    """Create a commit from currently staged files.

    Args:
        message: Commit message
        project_dir: Path to the project directory containing the git repository

    Returns:
        CommitResult dictionary containing:
        - success: True if commit was created successfully, False otherwise
        - commit_hash: Git commit SHA (first 7 characters) if successful, None otherwise
        - error: Error message if failed, None if successful
        - error_category: One of "signing_failed", "commit_failed",
          "validation_failed", or None on success.

    Note:
        - Only commits currently staged files
        - Requires non-empty commit message (after stripping whitespace)
        - Returns commit hash on success
        - Provides error details on failure
        - Uses existing is_git_repository() for validation
        - Uses has_staged_changes() to verify there's content to commit
        - Uses git porcelain (``repo.git.commit``) so ``commit.gpgsign``,
          ``user.signingkey``, ``gpg.format``, ``gpg.program``, and the
          ``pre-commit`` / ``commit-msg`` hooks are honored. Hooks now run
          by default (the previous plumbing call silently bypassed them).
    """
    logger.debug("Creating commit with message: %s in %s", message, project_dir)

    # Validate inputs
    if not message or not message.strip():
        error_msg = "Commit message cannot be empty or contain only whitespace"
        logger.error(error_msg)
        return {
            "success": False,
            "commit_hash": None,
            "error": error_msg,
            "error_category": "validation_failed",
            "returncode": None,
            "stderr": None,
        }

    if not is_git_repository(project_dir):
        error_msg = f"Directory is not a git repository: {project_dir}"
        logger.error(error_msg)
        return {
            "success": False,
            "commit_hash": None,
            "error": error_msg,
            "error_category": "validation_failed",
            "returncode": None,
            "stderr": None,
        }

    try:
        # Check if there are staged files to commit
        try:
            staged = has_staged_changes(project_dir)
        except GitCommandError as e:
            error_msg = f"Git error checking staged changes: {e}"
            logger.error(error_msg)
            return {
                "success": False,
                "commit_hash": None,
                "error": error_msg,
                "error_category": "commit_failed",
                "returncode": e.status if isinstance(e.status, int) else None,
                "stderr": str(e.stderr or ""),
            }
        if not staged:
            error_msg = "No staged files to commit"
            logger.error(error_msg)
            return {
                "success": False,
                "commit_hash": None,
                "error": error_msg,
                "error_category": "validation_failed",
                "returncode": None,
                "stderr": None,
            }

        # Create the commit via git porcelain so signing config and hooks apply
        with safe_repo_context(project_dir) as repo:
            stripped_message = message.strip()

            config_reader = repo.config_reader()
            commit_gpgsign = config_reader.get_value(
                "commit", "gpgsign", default="<unset>"
            )
            gpg_format = config_reader.get_value("gpg", "format", default="<unset>")
            user_signingkey = config_reader.get_value(
                "user", "signingkey", default="<unset>"
            )

            logger.debug(
                "Invoking git commit with args=('-m', %r); "
                "commit.gpgsign=%s, gpg.format=%s, user.signingkey=%s",
                stripped_message,
                commit_gpgsign,
                gpg_format,
                user_signingkey,
            )

            try:
                repo.git.commit("-m", stripped_message)
            except GitCommandError as e:
                category = _classify_commit_failure(str(e.stderr or ""))
                logger.debug(
                    "git commit failed: stderr=%r status=%s command=%r",
                    str(e.stderr or "")[:_STDERR_LOG_LIMIT],
                    e.status,
                    e.command,
                )
                error_msg = f"Git error creating commit: {e}"
                logger.error(error_msg)
                return {
                    "success": False,
                    "commit_hash": None,
                    "error": error_msg,
                    "error_category": category,
                    "returncode": e.status if isinstance(e.status, int) else None,
                    "stderr": str(e.stderr or ""),
                }

            commit_hash = repo.head.commit.hexsha[:GIT_SHORT_HASH_LENGTH]

            logger.debug(
                "Successfully created commit %s with message: %s",
                commit_hash,
                stripped_message,
            )

            return {
                "success": True,
                "commit_hash": commit_hash,
                "error": None,
                "error_category": None,
                # git commit exited 0; its stderr is not captured on success
                "returncode": 0,
                "stderr": None,
            }

    except InvalidGitRepositoryError as e:
        error_msg = f"Git error creating commit: {e}"
        logger.error(error_msg)
        return {
            "success": False,
            "commit_hash": None,
            "error": error_msg,
            "error_category": "validation_failed",
            "returncode": None,
            "stderr": None,
        }


def commit_paths(message: str, paths: list[Path], project_dir: Path) -> CommitResult:
    """Commit the working-tree content of ``paths`` only (``git commit --only``).

    Staged and unstaged changes to other paths stay uncommitted. Paths are
    matched literally (``*``, ``[`` and ``:(`` have no special meaning).

    Args:
        message: Commit message
        paths: Absolute paths, or paths relative to ``project_dir``
        project_dir: Path to the project directory containing the git repository

    Returns:
        CommitResult dictionary containing:
        - success: True if a commit was created
        - commit_hash: Short SHA of the new commit, None on failure
        - error: Error message on failure, None on success
        - error_category: ``"validation_failed"`` for an empty message, empty
          ``paths``, a non-repository, a path outside ``project_dir`` or an
          untracked path; ``"nothing_to_commit"`` when the paths have no
          changes; ``"signing_failed"`` / ``"commit_failed"`` when
          ``git commit`` fails; None on success.
        - returncode / stderr: From the failing git process, None when none ran

    Note:
        ``nothing_to_commit`` is decided by
        ``git diff --quiet <HEAD|empty tree> -- <paths>``, which compares
        the working tree of the paths with HEAD (the empty tree on an
        unborn HEAD). A path git doesn't know is ``nothing_to_commit`` only
        when no other given path has a change; mixed with a changed path,
        ``git commit --only`` fails with ``pathspec ... did not match``
        → ``commit_failed``.
    """
    logger.debug("Committing paths %s in %s", paths, project_dir)

    if not message or not message.strip():
        return _commit_failure(
            "Commit message cannot be empty or contain only whitespace",
            "validation_failed",
        )
    if not paths:
        return _commit_failure("No paths given to commit", "validation_failed")

    try:
        with safe_repo_context(project_dir) as repo:
            try:
                rel_paths = to_git_paths(paths, project_dir)
            except ValueError as e:
                return _commit_failure(str(e), "validation_failed")

            rc, out, err = run_git_raw(
                repo,
                "status",
                "--porcelain",
                "-z",
                "--",
                *rel_paths,
                literal_paths=True,
            )
            if rc != 0:
                return _commit_failure(
                    f"git status failed: {err.strip()}", "commit_failed", rc, err
                )

            entries = parse_status_z(out)
            untracked = [
                entry.path
                for entry in entries
                if entry.index_status == entry.worktree_status == "?"
            ]
            if untracked:
                return _commit_failure(
                    f"Untracked paths cannot be committed: {', '.join(untracked)}",
                    "validation_failed",
                )

            base_tree = _base_tree(repo)
            if not isinstance(base_tree, tuple):
                return base_tree
            base, _ = base_tree

            rc, _, err = run_git_raw(
                repo,
                "diff",
                "--quiet",
                "--no-ext-diff",
                "--ignore-submodules=dirty",
                base,
                "--",
                *rel_paths,
                literal_paths=True,
            )
            if (failure := _change_check(rc, err)) is not None:
                return failure

            return _run_commit(
                repo, ["--only", "-m", message.strip(), "--", *rel_paths]
            )
    except (InvalidGitRepositoryError, NoSuchPathError):
        return _commit_failure(
            f"Directory is not a git repository: {project_dir}", "validation_failed"
        )


def committed_files(project_dir: Path, rev: str = "HEAD") -> list[str]:
    """List the repo-relative paths changed by one commit.

    Args:
        project_dir: Path to the git repository
        rev: Commit to report; a root commit lists every file it adds

    Returns:
        Paths added, modified or deleted by ``rev``; empty if ``rev`` is
        option-like or unresolvable, or ``project_dir`` is not a repository.
    """
    if is_option_like(rev):
        return []
    try:
        with safe_repo_context(project_dir) as repo:
            rc, out, _ = run_git_raw(
                repo,
                "diff_tree",
                "--root",
                "--no-commit-id",
                "--name-only",
                "-r",
                "-z",
                rev,
            )
    except (InvalidGitRepositoryError, NoSuchPathError):
        return []
    if rc != 0:
        return []
    return [p for p in out.decode("utf-8", "replace").split("\0") if p]


def get_latest_commit_sha(project_dir: Path) -> str | None:
    """Get the SHA of the current HEAD commit.

    Args:
        project_dir: Path to the git repository

    Returns:
        The full SHA of HEAD, or None if not in a git repository
    """
    try:
        with safe_repo_context(project_dir) as repo:
            return repo.head.commit.hexsha
    except (InvalidGitRepositoryError, GitCommandError, ValueError, OSError):
        return None


def get_head_commit_info(project_dir: Path) -> tuple[str, datetime] | None:
    """Get HEAD's short SHA and committer date in UTC.

    Committer date, not author date: a rebase rewrites the committer date.

    Args:
        project_dir: Path to the git repository

    Returns:
        (short SHA, tz-aware UTC committer datetime), or None if HEAD
        cannot be read.
    """
    try:
        with safe_repo_context(project_dir) as repo:
            commit = repo.head.commit
            return (
                commit.hexsha[:GIT_SHORT_HASH_LENGTH],
                commit.committed_datetime.astimezone(UTC),
            )
    except (InvalidGitRepositoryError, GitCommandError, ValueError, OSError):
        return None
