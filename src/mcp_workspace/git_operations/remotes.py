"""Git remote operations for push, fetch, and GitHub URL parsing."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from git import Repo
from git.exc import GitCommandError, InvalidGitRepositoryError, NoSuchPathError

from mcp_workspace.utils.url_credentials import scrub_credentials

from ._push_retry import check_attempts, retry_push
from ._subprocess_git import run_git_timed
from .branch_queries import branch_exists, get_current_branch_name
from .core import (
    GIT_NONINTERACTIVE_ENV,
    BranchProbe,
    GitResult,
    RemoteBranchesResult,
    RemoteHeadResult,
    _clone_without_gc,
    is_option_like,
    logger,
    run_git_raw,
    safe_repo_context,
)
from .porcelain_parsers import parse_ls_remote_heads
from .rebase import git_version, rebase_abort, rebase_start
from .repository_status import get_working_tree_status, is_git_repository

if TYPE_CHECKING:
    from mcp_workspace.utils.repo_identifier import RepoIdentifier


def get_remote_url(project_dir: Path) -> str | None:
    """Get the raw remote origin URL from a git repository.

    Unlike ``get_repository_identifier`` which normalises to a
    RepoIdentifier, this returns the URL exactly as configured (SSH, HTTPS, any host).

    Args:
        project_dir: Path to the project directory containing a git repository.

    Returns:
        The raw origin URL string, or ``None`` if the directory is not a git
        repository or has no origin remote.
    """
    if not is_git_repository(project_dir):
        return None

    try:
        with safe_repo_context(project_dir) as repo:
            if "origin" not in [remote.name for remote in repo.remotes]:
                return None
            return str(repo.remotes.origin.url)
    except (InvalidGitRepositoryError, GitCommandError):
        return None


def clone_repo(url: str, target_path: Path) -> None:
    """Clone a git repository to *target_path*.

    Args:
        url: Remote repository URL to clone.
        target_path: Local filesystem path for the clone. May be an existing
            empty directory.

    Raises:
        ValueError: If *url* is empty, *target_path* is empty, *target_path*
            is an existing file or non-empty directory, or the git clone
            command fails. Credentials embedded in URLs are removed from the
            message, and the original exception is neither chained nor kept
            as context.
    """
    if not url or not url.strip():
        raise ValueError("URL cannot be empty")
    if not str(target_path) or str(target_path) == ".":
        raise ValueError("Target path cannot be empty")
    if target_path.exists() and (target_path.is_file() or any(target_path.iterdir())):
        raise ValueError(
            f"Target path exists and is not an empty directory: {target_path}"
        )

    error_msg: str | None = None
    try:
        _clone_without_gc(url, target_path)
    except GitCommandError as e:
        error_msg = (
            f"Failed to clone '{scrub_credentials(url)}': {scrub_credentials(str(e))}"
        )
    # Raised outside the except block: the GitCommandError holds the
    # unscrubbed URL and must not survive in __context__
    if error_msg is not None:
        raise ValueError(error_msg)


def git_push(
    project_dir: Path, force_with_lease: bool = False, *, attempts: int = 2
) -> dict[str, Any]:
    """Push current branch to origin remote.

    A push that fails with a transient GitHub error is retried.

    Args:
        project_dir: Path to the project directory containing git repository
        force_with_lease: If True, use --force-with-lease for safe force push (default: False)
        attempts: Push attempts, at least 1 (ValueError otherwise)

    Returns:
        Dictionary containing:
        - success: True if push succeeded, False otherwise
        - error: Error message if failed, None if successful
    """
    check_attempts(attempts)
    logger.debug("Pushing current branch to origin for %s", project_dir)

    if not is_git_repository(project_dir):
        error_msg = f"Directory is not a git repository: {project_dir}"
        logger.error(error_msg)
        return {"success": False, "error": error_msg}

    try:
        with safe_repo_context(project_dir) as repo:
            current_branch = repo.active_branch.name
            lease = ["--force-with-lease"] if force_with_lease else []
            retry_push(
                repo.git.push, *lease, "origin", current_branch, attempts=attempts
            )
            logger.debug("Pushed %s, lease=%s", current_branch, force_with_lease)
            return {"success": True, "error": None}

    except (InvalidGitRepositoryError, GitCommandError) as e:
        error_msg = f"Git error during push: {e}"
        logger.error(error_msg)
        return {"success": False, "error": error_msg}
    except Exception as e:  # pylint: disable=broad-exception-caught  # TODO: narrow to GitCommandError
        error_msg = f"Unexpected error during push: {e}"
        logger.error(error_msg)
        return {"success": False, "error": error_msg}


def push_branch(
    branch_name: str, project_dir: Path, set_upstream: bool = True, *, attempts: int = 2
) -> bool:
    """Push a git branch to origin remote.

    A push that fails with a transient GitHub error is retried.

    Args:
        branch_name: Name of the branch to push
        project_dir: Path to the project directory containing git repository
        set_upstream: Whether to set upstream tracking branch (default: True)
        attempts: Push attempts, at least 1 (ValueError otherwise)

    Returns:
        True if branch was pushed successfully, False otherwise
    """
    check_attempts(attempts)
    logger.debug("Pushing branch '%s' to origin in %s", branch_name, project_dir)

    if not is_git_repository(project_dir):
        logger.debug("Not a git repository: %s", project_dir)
        return False

    if not branch_name or not branch_name.strip():
        logger.error("Branch name cannot be empty")
        return False

    try:
        with safe_repo_context(project_dir) as repo:
            if not branch_exists(project_dir, branch_name):
                logger.error("Branch '%s' does not exist locally", branch_name)
                return False

            if "origin" not in [remote.name for remote in repo.remotes]:
                logger.error("No origin remote found")
                return False

            try:
                upstream = ["--set-upstream"] if set_upstream else []
                retry_push(
                    repo.git.push, *upstream, "origin", branch_name, attempts=attempts
                )
                logger.debug(
                    "Successfully pushed branch '%s'%s",
                    branch_name,
                    " with upstream tracking" if set_upstream else "",
                )

                return True

            except GitCommandError as e:
                logger.error("Failed to push branch '%s': %s", branch_name, e)
                return False

    except (InvalidGitRepositoryError, GitCommandError) as e:
        logger.error("Git error pushing branch: %s", e)
        return False
    except Exception as e:  # pylint: disable=broad-exception-caught  # TODO: narrow to GitCommandError
        logger.error("Unexpected error pushing branch: %s", e)
        return False


# First git release with `push --force-if-includes`
_FORCE_IF_INCLUDES_MIN_VERSION = (2, 30)


def _remote_tracking_reflog_exists(repo: Repo, branch: str) -> bool:
    """Check whether ``refs/remotes/origin/<branch>`` has a reflog.

    Returns:
        True if ``git reflog exists`` succeeds for the remote-tracking ref.
    """
    returncode, _, _ = run_git_raw(
        repo,
        "reflog",
        "exists",
        f"refs/remotes/origin/{branch}",
        env=GIT_NONINTERACTIVE_ENV,
    )
    return returncode == 0


def _remote_tracking_ref_exists(repo: Repo, branch: str) -> bool:
    """Check whether ``refs/remotes/origin/<branch>`` exists locally.

    Returns:
        True if ``git show-ref --verify`` finds the remote-tracking ref.
    """
    returncode, _, _ = run_git_raw(
        repo,
        "show_ref",
        "--verify",
        "--quiet",
        f"refs/remotes/origin/{branch}",
        env=GIT_NONINTERACTIVE_ENV,
    )
    return returncode == 0


def _force_push_precondition(repo: Repo, branch: str) -> str | None:
    """Return why ``branch`` cannot be force-pushed safely, or None.

    Returns:
        An error message for git older than 2.30, a branch without
        ``refs/remotes/origin/<branch>`` (never pushed) or one whose
        remote-tracking ref has no reflog (fresh clone); otherwise None.
    """
    if git_version(repo) < _FORCE_IF_INCLUDES_MIN_VERSION:
        return "git_push_force needs git 2.30+ (--force-if-includes)"
    if not _remote_tracking_ref_exists(repo, branch):
        return (
            f"{branch} has no remote-tracking ref refs/remotes/origin/{branch} "
            "(never pushed?); use git_push, a first push needs no force"
        )
    if not _remote_tracking_reflog_exists(repo, branch):
        return (
            f"refs/remotes/origin/{branch} has no reflog (fresh clone?); "
            "--force-if-includes would refuse falsely. "
            "Force-push via Bash after checking the remote branch"
        )
    return None


def push_current_branch(
    project_dir: Path, force: bool = False, *, attempts: int = 2
) -> GitResult:
    """Push the current branch to origin with -u and a full refspec.

    The refspec ``refs/heads/<b>:refs/heads/<b>`` cannot be mistaken for a tag
    of the same name. ``force`` adds ``--force-with-lease --force-if-includes``
    (never plain ``--force``) and is refused on git older than 2.30, when
    ``refs/remotes/origin/<b>`` does not exist (never pushed), and when it
    has no reflog (a fresh clone), where ``--force-if-includes`` would refuse
    falsely. A push that fails with a transient GitHub error is retried.

    Args:
        project_dir: Path to the project directory containing git repository
        force: Force-push with lease instead of a fast-forward push
        attempts: Push attempts, at least 1 (ValueError otherwise)

    Returns:
        GitResult; ``stderr`` holds git's scrubbed push output on success too.
        A non-repository, detached HEAD or failed force precondition is an
        error result with ``returncode`` and ``stderr`` None.
    """
    check_attempts(attempts)
    logger.debug("Pushing current branch in %s (force=%s)", project_dir, force)

    if not is_git_repository(project_dir):
        return {
            "success": False,
            "error": f"Not a git repository: {project_dir}",
            "returncode": None,
            "stderr": None,
        }

    branch = get_current_branch_name(project_dir)
    if branch is None:
        return {
            "success": False,
            "error": "HEAD is detached; check out a branch first",
            "returncode": None,
            "stderr": None,
        }

    if force:
        with safe_repo_context(project_dir) as repo:
            precondition_error = _force_push_precondition(repo, branch)
        if precondition_error is not None:
            return {
                "success": False,
                "error": precondition_error,
                "returncode": None,
                "stderr": None,
            }

    refspec = f"refs/heads/{branch}:refs/heads/{branch}"
    flags = ["-u", "--force-with-lease", "--force-if-includes"] if force else ["-u"]
    args = ("push", *flags, "origin", refspec)
    result = retry_push(run_git_timed, project_dir, *args, attempts=attempts)
    return {
        "success": result["success"],
        "error": result["error"],
        "returncode": result["returncode"],
        "stderr": result["stderr"],
    }


def fetch_remote(project_dir: Path, remote: str = "origin") -> bool:
    """Fetch latest changes from remote repository.

    Args:
        project_dir: Path to the project directory containing git repository
        remote: Name of the remote to fetch from (default: "origin")

    Returns:
        True if fetch was successful, False otherwise
    """
    logger.debug("Fetching from remote '%s' in %s", remote, project_dir)

    if not is_git_repository(project_dir):
        logger.debug("Not a git repository: %s", project_dir)
        return False

    # Validate remote name
    if not remote or not remote.strip():
        logger.error("Remote name cannot be empty")
        return False

    try:
        with safe_repo_context(project_dir) as repo:
            # Check if remote exists
            if remote not in [r.name for r in repo.remotes]:
                logger.error("Remote '%s' not found", remote)
                return False

            # Fetch from remote
            try:
                repo.git.fetch(remote)
                logger.debug("Successfully fetched from remote '%s'", remote)
                return True

            except GitCommandError as e:
                logger.error("Failed to fetch from remote '%s': %s", remote, e)
                return False

    except (InvalidGitRepositoryError, GitCommandError) as e:
        logger.error("Git error fetching from remote: %s", e)
        return False
    except Exception as e:  # pylint: disable=broad-exception-caught  # TODO: narrow to GitCommandError
        logger.error("Unexpected error fetching from remote: %s", e)
        return False


def pull(project_dir: Path) -> GitResult:
    """Pull the current branch from its upstream with ``git pull --no-edit``.

    Honors the repository's ``pull.rebase`` setting. A missing upstream
    (including detached HEAD) is detected before pulling, not from pull's
    stderr.

    Args:
        project_dir: Path to the project directory containing git repository

    Returns:
        GitResult; ``success`` is True when the pull completed. A non-repository
        is an error result with ``returncode`` and ``stderr`` None.
    """
    logger.debug("Pulling current branch in %s", project_dir)

    try:
        with safe_repo_context(project_dir) as repo:
            returncode, _, stderr = run_git_raw(
                repo,
                "rev_parse",
                "--abbrev-ref",
                "--symbolic-full-name",
                "@{u}",
                env=GIT_NONINTERACTIVE_ENV,
            )
            if returncode != 0:
                logger.debug("No upstream for current branch: %s", stderr)
                return {
                    "success": False,
                    "error": "No upstream branch configured for the current branch",
                    "returncode": returncode,
                    "stderr": stderr,
                }

            returncode, _, stderr = run_git_raw(
                repo, "pull", "--no-edit", env=GIT_NONINTERACTIVE_ENV
            )
    except (InvalidGitRepositoryError, NoSuchPathError):
        logger.debug("Not a git repository: %s", project_dir)
        return {
            "success": False,
            "error": f"Not a git repository: {project_dir}",
            "returncode": None,
            "stderr": None,
        }

    if returncode != 0:
        logger.debug("git pull failed (exit %s): %s", returncode, stderr)
        return {
            "success": False,
            "error": f"git pull failed (exit {returncode})",
            "returncode": returncode,
            "stderr": stderr,
        }
    return {"success": True, "error": None, "returncode": 0, "stderr": stderr}


def _ls_remote_heads(repo: Repo, *refs: str) -> tuple[int, bytes, str]:
    """Run ``git ls-remote --heads origin <refs>`` non-interactively.

    Returns:
        ``(returncode, stdout, stderr)`` from ``git ls-remote``.
    """
    return run_git_raw(
        repo, "ls_remote", "--heads", "origin", *refs, env=GIT_NONINTERACTIVE_ENV
    )


def probe_origin_branch(project_dir: Path, branch: str) -> BranchProbe:
    """Ask origin (git ls-remote, no fetch) whether ``refs/heads/<branch>`` exists.

    The full ref is queried, so ``main`` does not match ``team/main``.

    Args:
        project_dir: Path to the project directory containing git repository
        branch: Branch name to look for (without 'origin/' prefix)

    Returns:
        BranchProbe; ``exists`` is True/False when origin answered and None
        when it couldn't (unreachable, authentication failure). A blank branch
        name or a non-repository is an error result with ``returncode`` and
        ``stderr`` None.
    """
    logger.debug("Probing origin for branch '%s' in %s", branch, project_dir)

    if not branch or not branch.strip():
        return {
            "success": False,
            "error": "Branch name cannot be empty",
            "returncode": None,
            "stderr": None,
            "exists": None,
        }

    try:
        with safe_repo_context(project_dir) as repo:
            returncode, stdout, stderr = _ls_remote_heads(repo, f"refs/heads/{branch}")
    except (InvalidGitRepositoryError, NoSuchPathError):
        logger.debug("Not a git repository: %s", project_dir)
        return {
            "success": False,
            "error": f"Not a git repository: {project_dir}",
            "returncode": None,
            "stderr": None,
            "exists": None,
        }

    if returncode != 0:
        logger.debug("git ls-remote failed (exit %s): %s", returncode, stderr)
        return {
            "success": False,
            "error": f"git ls-remote failed (exit {returncode})",
            "returncode": returncode,
            "stderr": stderr,
            "exists": None,
        }
    return {
        "success": True,
        "error": None,
        "returncode": returncode,
        "stderr": stderr,
        "exists": bool(stdout.strip()),
    }


def remote_head_sha(project_dir: Path, branch: str) -> RemoteHeadResult:
    """Ask origin (git ls-remote, no fetch) for the tip of ``refs/heads/<branch>``.

    Runs through ``run_git_timed``, so a dead remote cannot hang the call. Only
    the exact ref counts: ``x`` does not match ``team/x``.

    Args:
        project_dir: Path to the project directory containing git repository
        branch: Branch name to look up (without 'origin/' prefix)

    Returns:
        RemoteHeadResult; ``sha`` is None with ``success`` True when origin has
        no such branch, and None with ``success`` False when origin couldn't
        answer. A blank or option-like branch name is an error result with
        ``returncode`` and ``stderr`` None.
    """
    logger.debug("Looking up origin tip of '%s' in %s", branch, project_dir)

    if not branch.strip() or is_option_like(branch):
        return {
            "success": False,
            "error": "Invalid branch name",
            "returncode": None,
            "stderr": None,
            "sha": None,
        }

    ref = f"refs/heads/{branch}"
    out = run_git_timed(project_dir, "ls-remote", "--heads", "origin", ref)
    result: RemoteHeadResult = {
        "success": out["success"],
        "error": out["error"],
        "returncode": out["returncode"],
        "stderr": out["stderr"],
        "sha": None,
    }
    if not out["success"]:
        return result

    for line in out["stdout"].splitlines():
        sha, _, line_ref = line.partition("\t")
        if line_ref == ref:
            result["sha"] = sha
            break
    return result


def list_remote_branches(project_dir: Path) -> RemoteBranchesResult:
    """List every head on origin (git ls-remote, no fetch), without truncation.

    Args:
        project_dir: Path to the project directory containing git repository

    Returns:
        RemoteBranchesResult; ``branches`` holds the names without the
        ``refs/heads/`` prefix. An empty remote is a successful empty list.
        An unreachable origin or a non-repository is an error result with
        ``branches`` empty; for a non-repository ``returncode`` and ``stderr``
        are None.
    """
    logger.debug("Listing origin branches in %s", project_dir)

    try:
        with safe_repo_context(project_dir) as repo:
            returncode, stdout, stderr = _ls_remote_heads(repo)
    except (InvalidGitRepositoryError, NoSuchPathError):
        logger.debug("Not a git repository: %s", project_dir)
        return {
            "success": False,
            "error": f"Not a git repository: {project_dir}",
            "returncode": None,
            "stderr": None,
            "branches": [],
        }

    if returncode != 0:
        logger.debug("git ls-remote failed (exit %s): %s", returncode, stderr)
        return {
            "success": False,
            "error": f"git ls-remote failed (exit {returncode})",
            "returncode": returncode,
            "stderr": stderr,
            "branches": [],
        }
    return {
        "success": True,
        "error": None,
        "returncode": returncode,
        "stderr": stderr,
        "branches": parse_ls_remote_heads(stdout),
    }


def get_repository_identifier(
    project_dir: Path,
) -> RepoIdentifier | None:
    """Get repository identifier from git remote origin.

    Returns RepoIdentifier if origin is a parseable git URL, None otherwise.

    Args:
        project_dir: Path to the project directory containing git repository

    Returns:
        RepoIdentifier if origin is parseable, None otherwise.
    """
    from mcp_workspace.utils.repo_identifier import RepoIdentifier

    logger.debug("Getting repository identifier for %s", project_dir)

    if not is_git_repository(project_dir):
        logger.debug("Not a git repository: %s", project_dir)
        return None

    try:
        with safe_repo_context(project_dir) as repo:
            # Check if origin remote exists
            if "origin" not in [remote.name for remote in repo.remotes]:
                logger.debug("No origin remote found in %s", project_dir)
                return None

            # Get origin remote URL
            origin_url = repo.remotes.origin.url
            logger.debug("Found origin URL: %s", scrub_credentials(origin_url))

            try:
                identifier = RepoIdentifier.from_repo_url(origin_url)
                logger.debug("Parsed repository identifier: %s", identifier)
                return identifier
            except ValueError:
                logger.debug(
                    "Could not parse as repository URL: %s",
                    scrub_credentials(origin_url),
                )
                return None

    except (InvalidGitRepositoryError, GitCommandError) as e:
        logger.debug("Git error getting repository URL: %s", e)
        return None
    except Exception as e:  # pylint: disable=broad-exception-caught  # TODO: narrow to GitCommandError
        logger.warning("Unexpected error getting repository URL: %s", e)
        return None


_MAX_DIRTY_PATHS_PER_BUCKET = 20


def format_dirty_tree(project_dir: Path) -> str:
    """Render the uncommitted changes of a working tree as a log block.

    Args:
        project_dir: Path to the project directory containing git repository

    Returns:
        An empty string when the working tree is clean, so callers can append
        it unconditionally. Otherwise a block starting with a newline, then
        ``Working tree:``, then one indented line per non-empty category of
        staged, modified and untracked paths. A category listing more than
        ``_MAX_DIRTY_PATHS_PER_BUCKET`` paths is truncated and annotated with
        the total count. Also empty when the status could not be read.
    """
    status = get_working_tree_status(project_dir)

    lines: list[str] = []
    for label in ("staged", "modified", "untracked"):
        paths = status[label]
        if not paths:
            continue

        shown = paths[:_MAX_DIRTY_PATHS_PER_BUCKET]
        line = f"  {label}: " + ", ".join(shown)
        if len(paths) > _MAX_DIRTY_PATHS_PER_BUCKET:
            line += (
                f" ... showing {_MAX_DIRTY_PATHS_PER_BUCKET} of {len(paths)} {label}"
            )
        lines.append(line)

    if not lines:
        return ""

    return "\nWorking tree:\n" + "\n".join(lines)


def rebase_onto_branch(project_dir: Path, target_branch: str) -> bool:
    """Attempt to rebase current branch onto origin/<target_branch>.

    Fetches from origin, then attempts rebase. If conflicts are detected,
    automatically aborts the rebase. A rebase already in progress is left
    alone (returns False). All outcomes are logged internally.

    NOTE: This function was moved from branches.py because it's inherently
    remote-aware (operates on origin/<branch>) and required fetch_remote.

    Args:
        project_dir: Path to the project directory containing git repository
        target_branch: Name of the branch to rebase onto (without 'origin/' prefix)

    Returns:
        True if rebase succeeded or branch is already up-to-date.
        False if rebase was skipped (conflicts, errors, etc.)

    Note:
        This function never raises exceptions - all errors are logged and
        result in False return value. Safe to call without try/except.
    """
    logger.debug(f"Attempting rebase onto origin/{target_branch} in {project_dir}")

    # Validate inputs
    if not is_git_repository(project_dir):
        logger.debug("Not a git repository: %s", project_dir)
        return False

    if not target_branch or not target_branch.strip():
        logger.debug("Target branch name is empty")
        return False

    try:
        # Fetch from origin first - fetch_remote is now in the same module
        if not fetch_remote(project_dir):
            logger.warning("Skipping rebase: failed to fetch from origin")
            return False

        result = rebase_start(project_dir, f"origin/{target_branch}")
        if result["status"] == "completed":
            logger.info("Successfully rebased onto origin/%s", target_branch)
            return True

        if result["status"] == "stopped_on_conflict":
            # Abort the rebase to restore original state
            abort = rebase_abort(project_dir)
            if abort["success"]:
                logger.info(
                    "Rebase onto origin/%s stopped on merge conflicts"
                    " - aborted, branch unchanged",
                    target_branch,
                )
            else:
                logger.warning(
                    "Failed to abort rebase: %s", abort["stderr"] or abort["error"]
                )
            return False

        # Other error (e.g. invalid branch name, rebase already in progress)
        logger.warning(
            f"Skipping rebase: {result['stderr'] or result['error']}"
            f"{format_dirty_tree(project_dir)}"
        )
        return False

    except Exception as e:  # pylint: disable=broad-exception-caught  # TODO: narrow to GitCommandError
        logger.warning(f"Unexpected error during rebase: {e}")
        return False
