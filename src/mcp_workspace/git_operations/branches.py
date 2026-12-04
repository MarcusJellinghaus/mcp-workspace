"""Branch operations for git repositories."""

from pathlib import Path

from git import Repo
from git.exc import GitCommandError, InvalidGitRepositoryError, NoSuchPathError

from ._push_retry import retry_push
from .branch_queries import validate_branch_name
from .core import (
    GIT_NONINTERACTIVE_ENV,
    FastForwardResult,
    FastForwardStatus,
    GitResult,
    is_option_like,
    logger,
    run_git_raw,
    safe_repo_context,
)
from .repository_status import is_git_repository


def create_branch(
    branch_name: str, project_dir: Path, from_branch: str | None = None
) -> bool:
    """Create a new git branch.

    Args:
        branch_name: Name of the branch to create
        project_dir: Path to the project directory containing git repository
        from_branch: Base branch to create from (defaults to current branch)

    Returns:
        True if branch was created successfully, False otherwise
    """
    logger.debug("Creating branch '%s' in %s", branch_name, project_dir)

    if not is_git_repository(project_dir):
        logger.debug("Not a git repository: %s", project_dir)
        return False

    # Validate branch name
    if not validate_branch_name(branch_name):
        logger.error(
            "Invalid branch name: '%s'. Must be non-empty and cannot contain: ~ ^ : ? * [",
            branch_name,
        )
        return False

    try:
        with safe_repo_context(project_dir) as repo:
            # Check if branch already exists
            existing_branches = [branch.name for branch in repo.branches]
            if branch_name in existing_branches:
                logger.debug("Branch '%s' already exists", branch_name)
                return False

            # Create new branch
            if from_branch:
                # Create from specified base branch
                try:
                    repo.git.checkout("-b", branch_name, from_branch)
                except GitCommandError as e:
                    logger.error(
                        "Failed to create branch from '%s': %s", from_branch, e
                    )
                    return False
            else:
                # Create from current branch
                try:
                    repo.git.checkout("-b", branch_name)
                except GitCommandError as e:
                    logger.error("Failed to create branch: %s", e)
                    return False

            logger.debug("Successfully created branch '%s'", branch_name)
            return True

    except (InvalidGitRepositoryError, GitCommandError) as e:
        logger.error("Git error creating branch: %s", e)
        return False
    except Exception as e:  # pylint: disable=broad-exception-caught  # TODO: narrow to GitCommandError
        logger.error("Unexpected error creating branch: %s", e)
        return False


def checkout_branch(branch_name: str, project_dir: Path) -> bool:
    """Checkout an existing git branch, creating from remote if needed.

    Args:
        branch_name: Name of the branch to checkout
        project_dir: Path to the project directory containing git repository

    Returns:
        True if branch was checked out successfully, False otherwise

    Note:
        If branch doesn't exist locally but exists on origin remote,
        will create a local tracking branch and check it out.
    """
    logger.debug("Checking out branch '%s' in %s", branch_name, project_dir)

    if not is_git_repository(project_dir):
        logger.debug("Not a git repository: %s", project_dir)
        return False

    # Validate branch name
    if not branch_name or not branch_name.strip():
        logger.error("Branch name cannot be empty")
        return False

    try:
        with safe_repo_context(project_dir) as repo:
            # Check if we're already on the target branch
            try:
                current_branch = repo.active_branch.name
                if current_branch == branch_name:
                    logger.debug("Already on branch '%s'", branch_name)
                    return True
            except TypeError:
                # In detached HEAD state, continue with checkout
                pass

            # Check if branch exists locally
            existing_branches = [branch.name for branch in repo.branches]
            branch_exists_locally = branch_name in existing_branches

            if not branch_exists_locally:
                # Check if branch exists on remote
                logger.debug(
                    "Branch '%s' not found locally, checking remote...", branch_name
                )

                # Fetch remote branches to ensure we have latest
                try:
                    if "origin" in [remote.name for remote in repo.remotes]:
                        repo.remotes.origin.fetch()
                        logger.debug("Fetched latest from origin")
                    else:
                        logger.error("No origin remote found")
                        return False
                except GitCommandError as e:
                    logger.error("Failed to fetch from origin: %s", e)
                    return False

                # Check remote branches
                remote_branches = [ref.name for ref in repo.remotes.origin.refs]
                remote_branch_name = f"origin/{branch_name}"

                if remote_branch_name in remote_branches:
                    logger.debug("Found branch on remote: %s", remote_branch_name)
                    # Create local tracking branch and checkout
                    try:
                        repo.git.checkout("-b", branch_name, remote_branch_name)
                        logger.debug(
                            "Created local tracking branch '%s' from '%s'",
                            branch_name,
                            remote_branch_name,
                        )
                        return True
                    except GitCommandError as e:
                        logger.error("Failed to create tracking branch: %s", e)
                        return False
                else:
                    logger.error(
                        "Branch '%s' does not exist locally or on remote", branch_name
                    )
                    return False

            # Branch exists locally, checkout directly
            try:
                repo.git.checkout(branch_name)
                logger.debug("Successfully checked out branch '%s'", branch_name)
                return True
            except GitCommandError as e:
                logger.error("Failed to checkout branch '%s': %s", branch_name, e)
                return False

    except (InvalidGitRepositoryError, GitCommandError) as e:
        logger.error("Git error checking out branch: %s", e)
        return False
    except Exception as e:  # pylint: disable=broad-exception-caught  # TODO: narrow to GitCommandError
        logger.error("Unexpected error checking out branch: %s", e)
        return False


def delete_branch(
    branch_name: str,
    project_dir: Path,
    force: bool = False,
    delete_remote: bool = False,
) -> bool:
    """Delete a git branch locally and optionally from remote.

    Args:
        branch_name: Name of the branch to delete
        project_dir: Path to the project directory containing git repository
        force: If True, force delete even if branch is not fully merged (default: False)
        delete_remote: If True, also delete the branch from remote origin (default: False)

    Returns:
        True if branch was deleted successfully, False otherwise

    Note:
        - Cannot delete the currently active branch (will return False)
        - With force=False, deletion fails if branch has unmerged changes
        - With delete_remote=True, will attempt to delete from origin remote
        - A remote delete that fails with a transient GitHub error is retried
    """
    logger.debug(
        "Deleting branch '%s' in %s (force=%s, remote=%s)",
        branch_name,
        project_dir,
        force,
        delete_remote,
    )

    if not is_git_repository(project_dir):
        logger.debug("Not a git repository: %s", project_dir)
        return False

    # Validate branch name
    if not branch_name or not branch_name.strip():
        logger.error("Branch name cannot be empty")
        return False

    try:
        with safe_repo_context(project_dir) as repo:
            # Check if branch exists
            existing_branches = [branch.name for branch in repo.branches]
            if branch_name not in existing_branches:
                logger.debug("Branch '%s' does not exist locally", branch_name)
                return False

            # Cannot delete the currently active branch
            try:
                current_branch = repo.active_branch.name
                if current_branch == branch_name:
                    logger.error(
                        "Cannot delete currently active branch '%s'", branch_name
                    )
                    return False
            except TypeError:
                # In detached HEAD state, can proceed
                pass

            # Delete local branch
            try:
                if force:
                    repo.git.branch("-D", branch_name)
                    logger.debug("Force deleted local branch '%s'", branch_name)
                else:
                    repo.git.branch("-d", branch_name)
                    logger.debug("Deleted local branch '%s'", branch_name)
            except GitCommandError as e:
                logger.error("Failed to delete local branch '%s': %s", branch_name, e)
                return False

            # Delete remote branch if requested
            if delete_remote:
                try:
                    if "origin" in [remote.name for remote in repo.remotes]:
                        retry_push(repo.git.push, "origin", "--delete", branch_name)
                        logger.debug("Deleted remote branch 'origin/%s'", branch_name)
                    else:
                        logger.debug("No origin remote found, skipping remote deletion")
                except GitCommandError as e:
                    # Remote branch might not exist or already deleted
                    logger.debug("Could not delete remote branch: %s", e)
                    # Don't fail the operation if remote deletion fails

            logger.debug("Successfully deleted branch '%s'", branch_name)
            return True

    except (InvalidGitRepositoryError, GitCommandError) as e:
        logger.error("Git error deleting branch: %s", e)
        return False
    except Exception as e:  # pylint: disable=broad-exception-caught  # TODO: narrow to GitCommandError
        logger.error("Unexpected error deleting branch: %s", e)
        return False


def _result(returncode: int | None, stderr: str | None, error_text: str) -> GitResult:
    """Build a GitResult that succeeds only when git ran and exited 0.

    Returns:
        A success result for ``returncode`` 0, else an error with ``error_text``.
    """
    if returncode == 0:
        return {"success": True, "error": None, "returncode": 0, "stderr": stderr}
    return {
        "success": False,
        "error": error_text,
        "returncode": returncode,
        "stderr": stderr,
    }


def _reject_option_like(*values: str | None) -> GitResult | None:
    """Return an error result if any value would be parsed as a git option."""
    for value in values:
        if value is not None and is_option_like(value):
            return _result(None, None, f"Argument must not start with '-': {value}")
    return None


def _not_a_repository(project_dir: Path) -> GitResult:
    """Return the error result for a directory that is not a repository."""
    logger.debug("Not a git repository: %s", project_dir)
    return _result(None, None, f"Not a git repository: {project_dir}")


def _ref_exists(repo: Repo, ref: str) -> bool:
    """Return True if the full ref ``ref`` exists locally."""
    returncode, _, _ = run_git_raw(
        repo, "show_ref", "--verify", "--quiet", ref, env=GIT_NONINTERACTIVE_ENV
    )
    return returncode == 0


def create_and_switch_branch(
    project_dir: Path, name: str, start_ref: str | None = None, no_track: bool = False
) -> GitResult:
    """Create branch ``name`` and check it out (``git checkout -b``).

    The caller validates ``name`` and resolves ``start_ref``; only option-like
    values are rejected here. Never fetches.

    Args:
        project_dir: Path to the project directory containing git repository
        name: Branch to create
        start_ref: Ref to start from; HEAD when None
        no_track: Pass ``--no-track`` so no upstream is configured

    Returns:
        GitResult; on failure ``stderr`` carries git's message.
    """
    logger.debug("Creating and switching to '%s' in %s", name, project_dir)
    rejected = _reject_option_like(name, start_ref)
    if rejected is not None:
        return rejected

    args = [
        *(["--no-track"] if no_track else []),
        "-b",
        name,
        *([start_ref] if start_ref else []),
    ]
    try:
        with safe_repo_context(project_dir) as repo:
            returncode, _, stderr = run_git_raw(
                repo, "checkout", *args, env=GIT_NONINTERACTIVE_ENV
            )
    except (InvalidGitRepositoryError, NoSuchPathError):
        return _not_a_repository(project_dir)
    return _result(returncode, stderr, f"git checkout -b failed (exit {returncode})")


def switch_branch(project_dir: Path, name: str) -> GitResult:
    """Check out local branch ``name``, or create it from ``origin/<name>``.

    A name present only as ``refs/remotes/origin/<name>`` becomes a local branch
    tracking it. Never fetches.

    Args:
        project_dir: Path to the project directory containing git repository
        name: Branch to switch to

    Returns:
        GitResult; on failure ``stderr`` carries git's message, and an unknown
        name is an error with ``returncode`` and ``stderr`` None.
    """
    logger.debug("Switching to '%s' in %s", name, project_dir)
    rejected = _reject_option_like(name)
    if rejected is not None:
        return rejected

    remote_ref = f"refs/remotes/origin/{name}"
    try:
        with safe_repo_context(project_dir) as repo:
            if _ref_exists(repo, f"refs/heads/{name}"):
                returncode, _, stderr = run_git_raw(
                    repo, "checkout", name, "--", env=GIT_NONINTERACTIVE_ENV
                )
            elif _ref_exists(repo, remote_ref):
                returncode, _, stderr = run_git_raw(
                    repo,
                    "checkout",
                    "--track",
                    "-b",
                    name,
                    remote_ref,
                    env=GIT_NONINTERACTIVE_ENV,
                )
            else:
                return _result(
                    None,
                    None,
                    f"Branch '{name}' not found locally or as origin/{name}; "
                    "git_branch(update=True) fetches first",
                )
    except (InvalidGitRepositoryError, NoSuchPathError):
        return _not_a_repository(project_dir)
    return _result(returncode, stderr, f"git checkout failed (exit {returncode})")


def _ff_result(  # pylint: disable=too-many-arguments
    status: FastForwardStatus,
    *,
    old_sha: str | None = None,
    new_sha: str | None = None,
    local_only: int = 0,
    origin_only: int = 0,
    error: str | None = None,
    returncode: int | None = None,
    stderr: str | None = None,
) -> FastForwardResult:
    """Build a FastForwardResult; ``success`` follows from ``status``.

    Returns:
        The result, with ``new_sha`` defaulting to ``old_sha``.
    """
    return {
        "success": status in ("updated", "up_to_date"),
        "error": error,
        "returncode": returncode,
        "stderr": stderr,
        "status": status,
        "old_sha": old_sha,
        "new_sha": new_sha if new_sha is not None else old_sha,
        "local_only": local_only,
        "origin_only": origin_only,
    }


def _ff_git_error(command: str, returncode: int, stderr: str) -> FastForwardResult:
    """Build the result for an unexpected non-zero git exit.

    Returns:
        A ``status="error"`` result naming ``command`` and its exit code.
    """
    return _ff_result(
        "error",
        error=f"git {command} failed (exit {returncode})",
        returncode=returncode,
        stderr=stderr,
    )


def _git_out(repo: Repo, command: str, *args: str) -> tuple[int, str, str]:
    """Run git non-interactively without raising on a non-zero exit.

    Returns:
        ``(returncode, stdout, stderr)``; stdout decoded and stripped.
    """
    returncode, out, err = run_git_raw(repo, command, *args, env=GIT_NONINTERACTIVE_ENV)
    return returncode, out.decode("utf-8", errors="replace").strip(), err


def _fast_forward(repo: Repo) -> FastForwardResult:
    """Fast-forward the branch HEAD points to; see fast_forward_current_branch.

    Returns:
        The FastForwardResult for ``repo``.
    """
    returncode, head, stderr = _git_out(repo, "symbolic_ref", "-q", "HEAD")
    if returncode != 0 or not head.startswith("refs/heads/"):
        return _ff_result(
            "error",
            error="HEAD is detached; check out a branch first",
            returncode=returncode,
            stderr=stderr,
        )
    remote = "refs/remotes/origin/" + head.removeprefix("refs/heads/")

    returncode, old_sha, stderr = _git_out(repo, "rev_parse", "--verify", head)
    if returncode != 0:
        return _ff_git_error("rev-parse", returncode, stderr)
    if not _ref_exists(repo, remote):
        return _ff_result("no_origin_branch", old_sha=old_sha, returncode=0)

    returncode, counts, stderr = _git_out(
        repo, "rev_list", "--left-right", "--count", f"{head}...{remote}"
    )
    if returncode != 0:
        return _ff_git_error("rev-list", returncode, stderr)
    local_only, origin_only = (int(n) for n in counts.split())
    if origin_only == 0:
        return _ff_result(
            "up_to_date", old_sha=old_sha, local_only=local_only, returncode=0
        )
    if local_only > 0:
        return _ff_result(
            "diverged",
            old_sha=old_sha,
            local_only=local_only,
            origin_only=origin_only,
            returncode=0,
        )

    # --no-autostash: merge.autoStash would turn git's refusal into a
    # conflicted tree plus a stash entry.
    returncode, _, merge_stderr = _git_out(
        repo, "merge", "--ff-only", "--no-autostash", remote
    )
    if returncode != 0:
        return _ff_result(
            "blocked",
            old_sha=old_sha,
            origin_only=origin_only,
            returncode=returncode,
            stderr=merge_stderr,
        )
    returncode, new_sha, stderr = _git_out(repo, "rev_parse", "--verify", head)
    if returncode != 0:
        return _ff_git_error("rev-parse", returncode, stderr)
    return _ff_result(
        "updated",
        old_sha=old_sha,
        new_sha=new_sha,
        origin_only=origin_only,
        returncode=0,
        stderr=merge_stderr,
    )


def fast_forward_current_branch(project_dir: Path) -> FastForwardResult:
    """Fast-forward the checked-out branch to ``refs/remotes/origin/<branch>``.

    Never fetches, pushes, rebases or creates a merge commit. Uses the same-name
    remote-tracking ref, not the configured upstream; full refs only, so a tag of
    the same name is never picked up.

    Args:
        project_dir: Path to the project directory containing git repository

    Returns:
        FastForwardResult; a detached HEAD or a failing git command is
        ``status="error"``.
    """
    logger.debug("Fast-forwarding current branch in %s", project_dir)
    try:
        with safe_repo_context(project_dir) as repo:
            return _fast_forward(repo)
    except (InvalidGitRepositoryError, NoSuchPathError):
        return _ff_result("error", error=_not_a_repository(project_dir)["error"])


def delete_local_branch_force(project_dir: Path, name: str) -> GitResult:
    """Delete local branch ``name`` with ``git branch -D``.

    Args:
        project_dir: Path to the project directory containing git repository
        name: Branch to delete

    Returns:
        GitResult; on failure (e.g. the current branch) ``stderr`` carries
        git's message.
    """
    logger.debug("Force-deleting branch '%s' in %s", name, project_dir)
    rejected = _reject_option_like(name)
    if rejected is not None:
        return rejected

    try:
        with safe_repo_context(project_dir) as repo:
            returncode, _, stderr = run_git_raw(
                repo, "branch", "-D", name, env=GIT_NONINTERACTIVE_ENV
            )
    except (InvalidGitRepositoryError, NoSuchPathError):
        return _not_a_repository(project_dir)
    return _result(returncode, stderr, f"git branch -D failed (exit {returncode})")
