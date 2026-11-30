"""Git commit operations for creating commits."""

import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from git import Repo
from git.exc import GitCommandError, InvalidGitRepositoryError, NoSuchPathError

from .core import (
    GIT_SHORT_HASH_LENGTH,
    CommitResult,
    _chunk_paths,
    is_option_like,
    logger,
    run_git_raw,
    safe_repo_context,
    to_git_paths,
)
from .porcelain_parsers import DiffRawEntry, parse_diff_raw_z, parse_status_z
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
_SUBMODULE_MODE = "160000"
_REGULAR_FILE_MODE = "100644"
# State files (in the per-worktree git dir) that make git refuse a partial
# commit, with git's own wording for the refusal
_PARTIAL_COMMIT_STATE = (
    ("MERGE_HEAD", "cannot do a partial commit during a merge."),
    ("CHERRY_PICK_HEAD", "cannot do a partial commit during a cherry-pick."),
)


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


def _needs_temp_index(entries: list[DiffRawEntry]) -> bool:
    """Decide whether the staged entries carry a mode ``--only`` would lose.

    Args:
        entries: ``git diff --cached --raw`` entries of the given paths

    Returns:
        True if an ``M``/``T`` entry's index mode differs from HEAD's, or an
        ``A`` entry's index mode is not ``100644``. Deletions, unmerged
        entries and submodules never trigger.
    """
    for entry in entries:
        if entry.status in ("D", "U") or _SUBMODULE_MODE in (
            entry.src_mode,
            entry.dst_mode,
        ):
            continue
        if entry.status in ("M", "T") and entry.dst_mode != entry.src_mode:
            return True
        if entry.status == "A" and entry.dst_mode != _REGULAR_FILE_MODE:
            return True
    return False


# `git commit --only` rebuilds the paths from HEAD + working tree, so a mode
# that exists only in the index is lost under core.fileMode=false. This route
# builds a temporary index that starts from the staged entries instead.
# Precedent: IntelliJ's case-only-rename handling
# (https://blog.jetbrains.com/idea/2016/06/how-to-support-case-only-rename-in-git/).
def _commit_via_temp_index(
    repo: Repo,
    message: str,
    rel_paths: list[str],
    entries: list[DiffRawEntry],
    base: str,
    unborn: bool,
) -> CommitResult:
    """Commit ``rel_paths`` through a temporary index.

    The temporary index is HEAD (empty when unborn), plus the staged entries
    of the paths, plus their working-tree content (``add -u``). After the
    commit the real index entries of the paths are reset to the new HEAD;
    other staged paths are untouched.

    Args:
        repo: Repository to commit in
        message: Stripped commit message
        rel_paths: Repo-relative paths to commit
        entries: ``git diff --cached --raw`` entries of the paths
        base: ``HEAD``, or the empty tree on an unborn HEAD
        unborn: True if HEAD has no commit yet

    Returns:
        CommitResult; a failed real-index reset is logged and still a success.
        ``commit_failed`` without running git during a merge or cherry-pick.
    """
    # Unlike `--only`, a plain commit from a temporary index does not refuse
    # a partial commit during a merge or cherry-pick, so refuse it here
    for state_file, refusal in _PARTIAL_COMMIT_STATE:
        if (Path(repo.git_dir) / state_file).exists():
            return _commit_failure(refusal, "commit_failed")

    # The index file must not exist yet: git rejects a 0-byte index
    tmpdir = tempfile.mkdtemp(prefix="mcp-commit-")
    env = {"GIT_INDEX_FILE": str(Path(tmpdir) / "index")}
    try:
        copies = [
            f"{e.dst_mode},{e.dst_sha},{e.path}"
            for e in entries
            if e.status in ("A", "M", "T")
        ]
        calls: list[tuple[str, ...]] = [] if unborn else [("read_tree", "HEAD")]
        calls += [
            ("update_index", "--add", *[a for c in chunk for a in ("--cacheinfo", c)])
            for chunk in _chunk_paths(copies, overhead=len("--cacheinfo "))
        ]
        calls.append(("add", "-u", "--", *rel_paths))
        for call in calls:
            rc, _, err = run_git_raw(repo, *call, env=env, literal_paths=True)
            if rc != 0:
                git_command = call[0].replace("_", "-")
                return _commit_failure(
                    f"git {git_command} failed: {err.strip()}",
                    "commit_failed",
                    rc,
                    err,
                )

        rc, _, err = run_git_raw(
            repo, "diff_index", "--cached", "--quiet", base, env=env, literal_paths=True
        )
        if (failure := _change_check(rc, err)) is not None:
            return failure

        result = _run_commit(repo, ["-m", message], env)
        if result["success"]:
            rc, _, err = run_git_raw(
                repo, "reset", "-q", "HEAD", "--", *rel_paths, literal_paths=True
            )
            if rc != 0:
                logger.warning(
                    "Committed %s, but resetting the index of %s failed: %s",
                    result["commit_hash"],
                    rel_paths,
                    err.strip(),
                )
        return result
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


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
    """Commit exactly ``paths``.

    The commit holds the working-tree content of ``paths``; staged and
    unstaged changes to other paths stay uncommitted. Paths are matched
    literally (``*``, ``[`` and ``:(`` have no special meaning).

    Two routes, chosen by ``git diff --cached --raw`` on the paths:

    - ``--only`` route (default): ``git commit --only -- <paths>``.
    - temp-index route, when a staged entry carries a mode ``--only`` would
      lose (index mode differs from HEAD's, or a new file is not
      ``100644``; never deletions, conflicts or submodules): a temporary
      index is built from HEAD, the staged entries of the paths and their
      working-tree content (``add -u``), committed, and the real index
      entries of the paths are reset to the new HEAD. Under
      ``core.fileMode=false`` this keeps a mode staged with ``--chmod``.
      During a merge or cherry-pick this route refuses the commit with
      git's wording (``commit_failed``), as ``--only`` does.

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
        ``nothing_to_commit`` compares against HEAD (the empty tree on an
        unborn HEAD): on the ``--only`` route
        ``git diff --quiet <base> -- <paths>`` (working tree of the paths),
        on the temp-index route ``git diff-index --cached --quiet <base>``
        (the temporary index).

        A path git doesn't know: on the ``--only`` route it is
        ``nothing_to_commit`` alone, and ``commit_failed`` mixed with a
        changed path (``pathspec ... did not match``); on the temp-index
        route ``add -u`` fails → ``commit_failed``.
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
            base, unborn = base_tree

            rc, out, err = run_git_raw(
                repo,
                "diff",
                "--cached",
                "--raw",
                "-z",
                "--no-renames",
                "--no-abbrev",
                "--ita-visible-in-index",
                "--",
                *rel_paths,
                literal_paths=True,
            )
            if rc != 0:
                return _commit_failure(
                    f"git diff failed: {err.strip()}", "commit_failed", rc, err
                )
            staged = parse_diff_raw_z(out)
            if _needs_temp_index(staged):
                return _commit_via_temp_index(
                    repo, message.strip(), rel_paths, staged, base, unborn
                )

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
