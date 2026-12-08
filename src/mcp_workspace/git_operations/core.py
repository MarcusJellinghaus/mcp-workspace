"""Core utilities and shared infrastructure for git operations."""

import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Literal, TypedDict

import gitdb.util
from git import Repo
from git.exc import InvalidGitRepositoryError, NoSuchPathError

# Use same logging pattern as existing modules (see file_operations.py)
logger = logging.getLogger(__name__)

# Constants for git operations
PLACEHOLDER_HASH = "0" * 7
GIT_SHORT_HASH_LENGTH = 7
_OBJECT_FORMATS = ("sha1", "sha256")

# Keep git from waiting on a human: no terminal credential prompt, no Git
# Credential Manager dialog, and any editor git would open (rebase --continue,
# commit without -m) exits at once.
# Passed per call via `env=` so nothing leaks into the shared Git object.
GIT_NONINTERACTIVE_ENV: dict[str, str] = {
    "GIT_TERMINAL_PROMPT": "0",
    "GCM_INTERACTIVE": "never",
    "GIT_EDITOR": "true",
}


class GitResult(TypedDict):
    """Base result of a git operation.

    ``success`` is True only when the goal was reached. ``error`` is None for a
    normal-but-not-done outcome (e.g. a rebase stopped on a conflict).
    ``returncode`` and ``stderr`` are None when no git process ran.
    """

    success: bool
    error: str | None
    returncode: int | None
    stderr: str | None


# Type alias for commit result structure
class CommitResult(GitResult):
    """Result of a git commit operation."""

    commit_hash: str | None
    error_category: (
        Literal[
            "signing_failed", "commit_failed", "validation_failed", "nothing_to_commit"
        ]
        | None
    )


class StatusResult(GitResult):
    """Result of a working-tree status query.

    Paths are repo-relative with forward slashes. ``clean`` is never True
    on failure.
    """

    clean: bool
    staged: list[str]
    modified: list[str]
    untracked: list[str]


class RebaseProbe(GitResult):
    """Result of a dry-run rebase conflict probe.

    ``success`` is True only for ``clean``. A ``conflict`` has ``error`` None
    and lists the conflicted repo-relative paths in ``files``.
    """

    status: Literal["conflict", "clean", "unsupported", "error"]
    files: list[str]


class RebaseResult(GitResult):
    """Result of starting or driving a rebase.

    ``success`` is True only for ``completed``. ``stopped_on_conflict`` means
    the rebase stopped and is still in progress, with ``error`` None. That
    includes a stop with no unmerged paths (an empty commit, a hook); use
    ``list_unmerged_paths`` to tell. A failed command is
    ``stopped_on_conflict`` only if git left the rebase in progress,
    otherwise ``error``.
    """

    status: Literal["completed", "stopped_on_conflict", "error"]


class BranchProbe(GitResult):
    """Result of asking origin whether a branch exists.

    ``exists`` is None when origin couldn't answer; ``success`` is True iff
    ``exists`` is True or False.
    """

    exists: bool | None


class RemoteHeadResult(GitResult):
    """Result of asking origin for one branch's tip.

    ``sha`` is the full SHA, or None when origin has no such branch or could
    not answer; ``success`` tells the two apart.
    """

    sha: str | None


class RemoteBranchesResult(GitResult):
    """Result of listing the heads on origin.

    ``branches`` is empty on failure; a failure is never a successful empty
    list.
    """

    branches: list[str]


FastForwardStatus = Literal[
    "updated", "up_to_date", "diverged", "blocked", "no_origin_branch", "error"
]


class FastForwardResult(GitResult):
    """Result of fast-forwarding the current branch to ``origin/<branch>``.

    ``success`` is True only for ``updated`` and ``up_to_date``. ``diverged``,
    ``blocked`` and ``no_origin_branch`` have ``error`` None; ``blocked`` carries
    git's refusal in ``stderr``. SHAs are full; counts are 0 when not computed.
    """

    status: FastForwardStatus
    old_sha: str | None  # branch tip before; None only for "error"
    new_sha: str | None  # tip after "updated", else same as old_sha
    local_only: int  # commits on the branch not on origin/<branch>
    origin_only: int  # commits on origin/<branch> not on the branch


class ConflictBlobEntry(TypedDict):
    """One unmerged path: the index stages present and whether any is binary."""

    path: str
    stages: list[int]  # subset of 1 (base), 2 (ours), 3 (theirs), ascending
    is_binary: bool


class ConflictBlobInfoResult(GitResult):
    """Result of inspecting the blobs of all unmerged paths.

    ``entries`` is sorted by path and empty on failure.
    """

    entries: list[ConflictBlobEntry]


class ConflictStageResult(GitResult):
    """Result of reading one index stage of an unmerged path.

    An absent side (e.g. deleted) is ``success=True, content=None,
    is_binary=False``; a binary blob is ``success=True, content=None,
    is_binary=True``.
    """

    content: str | None
    is_binary: bool


class TreeEntry(TypedDict):
    """One entry of a tree listing; ``path`` is repo-relative."""

    mode: str
    type: str  # "blob" | "tree" | "commit"
    sha: str
    path: str


class TreeListing(GitResult):
    """Result of listing a directory at a ref.

    ``entries`` is empty on failure and for a path absent at the ref.
    """

    entries: list[TreeEntry]


# Type alias for git push result structure
class PushResult(TypedDict):
    """Result of a git push operation."""

    success: bool
    error: str | None


class _NoGcRepo(Repo):
    """Repo whose close() skips GitPython's forced gc.collect() on Windows.

    On Windows, ``Repo.close()`` runs ``gc.collect()`` twice, and
    ``Repo.__del__`` calls ``close()`` again: four full collections per repo,
    each costing more as the heap grows. Overriding ``close()`` also covers
    ``__del__``, which calls it.

    A subclass rather than a patch of ``git.Repo.close``: mcp_coder uses
    GitPython in the same process and keeps GitPython's own behaviour.
    """

    def close(self) -> None:
        """End the persistent git processes and release unused memory maps."""
        # ``__del__`` also runs on a half-built object when ``Repo()`` fails.
        if self.git:
            self.git.clear_cache()
            gitdb.util.mman.collect()


def _close_repo_safely(repo: Repo) -> None:
    """Close a GitPython repository; errors are logged, never raised."""
    try:
        repo.close()
    except Exception as e:  # pylint: disable=broad-exception-caught
        # Cleanup is best effort
        logger.debug("Error during repository cleanup (non-critical): %s", e)


def _clone_without_gc(url: str, target_path: Path) -> None:
    """Clone *url* into *target_path* as a ``_NoGcRepo`` and close it at once.

    A failed clone propagates GitPython's ``GitCommandError`` unchanged.
    """
    _close_repo_safely(_NoGcRepo.clone_from(url, str(target_path)))


@contextmanager
def safe_repo_context(project_dir: Path) -> Iterator[Repo]:
    """Context manager for safely handling GitPython repository objects.

    Ensures proper cleanup of repository objects to prevent Windows handle issues.

    Args:
        project_dir: Path to the git repository directory

    Yields:
        Repo: GitPython repository object
    """
    repo = None
    try:
        repo = _NoGcRepo(project_dir, search_parent_directories=False)
        yield repo
    finally:
        if repo:
            _close_repo_safely(repo)


def run_git_text(repo: Repo, method: str, *args: str) -> str:
    """Run a git method and decode its output as UTF-8.

    Forces UTF-8 decoding of git stdout (GitPython otherwise decodes with the
    OS locale code page, e.g. cp1252 on Windows). GitPython already strips the
    single trailing newline in bytes mode (``strip_newline_in_stdout``), same
    as string mode, so no extra stripping happens here — stripping more would
    drop trailing blank lines from blob content (``show HEAD:<file>``).

    Returns:
        The command's stdout decoded as UTF-8 (invalid bytes replaced).
    """
    raw_bytes = getattr(repo.git, method)(*args, stdout_as_string=False)
    text: str = raw_bytes.decode("utf-8", errors="replace")
    return text


def run_git_raw(
    repo: Repo,
    command: str,
    *args: str,
    env: dict[str, str] | None = None,
    literal_paths: bool = False,
    strip_newline: bool = True,
) -> tuple[int, bytes, str]:
    """Run a git command without raising on a nonzero exit.

    Args:
        repo: Repository to run the command in
        command: GitPython method name (e.g. ``"rev_parse"``, ``"ls_files"``)
        *args: Command-line arguments passed to git
        env: Extra environment variables for this call only
        literal_paths: Set ``GIT_LITERAL_PATHSPECS=1`` so ``*``, ``[`` and
            ``:(`` in paths are matched literally
        strip_newline: Strip the single trailing newline from stdout; pass
            False wherever blob content is returned

    Returns:
        ``(returncode, stdout_bytes, stderr_text)``; stderr is decoded as
        UTF-8 (invalid bytes replaced) if GitPython hands back bytes.
    """
    call_env = dict(env or {})
    if literal_paths:
        call_env["GIT_LITERAL_PATHSPECS"] = "1"
    status, out, err = getattr(repo.git, command)(
        *args,
        with_extended_output=True,
        with_exceptions=False,
        stdout_as_string=False,
        strip_newline_in_stdout=strip_newline,
        env=call_env or None,
    )
    err_text = (
        err.decode("utf-8", errors="replace") if isinstance(err, bytes) else str(err)
    )
    stdout = out if isinstance(out, bytes) else (out or "").encode("utf-8")
    return int(status), stdout, err_text


def read_object_format(repo: Repo) -> str:
    """Return the repository's object format (``rev-parse --show-object-format``).

    There is no fallback: a wrong guess would hide a SHA-1/SHA-256 mismatch.

    Args:
        repo: Repository to ask

    Returns:
        ``"sha1"`` or ``"sha256"``.

    Raises:
        ValueError: If git fails (naming its stderr) or prints anything else
            (naming the output).
    """
    returncode, out, err = run_git_raw(repo, "rev_parse", "--show-object-format")
    if returncode != 0:
        raise ValueError(f"Git could not report the object format: {err.strip()}")
    value = out.decode("utf-8", errors="replace").strip()
    if value not in _OBJECT_FORMATS:
        raise ValueError(f"Unknown git object format: {value!r}")
    return value


def is_option_like(value: str) -> bool:
    """Return True if a caller-supplied ref/sha would be parsed as an option."""
    return value.startswith("-")


def to_git_paths(paths: Sequence[Path], project_dir: Path) -> list[str]:
    """Convert absolute or project-relative paths to repo-relative git paths.

    Args:
        paths: Absolute paths, or paths relative to ``project_dir``
        project_dir: Repository working directory

    Returns:
        Repo-relative paths using forward slashes, in input order. A final
        symlink is not followed, so a tracked symlink keeps its own path.

    Raises:
        ValueError: If a path lies outside ``project_dir``.
    """
    base = project_dir.resolve()
    result: list[str] = []
    for path in paths:
        absolute = path if path.is_absolute() else project_dir / path
        if absolute.name in ("", ".."):
            resolved = absolute.resolve()
        else:
            # Resolve only the parent: the path names git's entry, not its target
            resolved = absolute.parent.resolve() / absolute.name
        try:
            result.append(_normalize_git_path(resolved, base))
        except ValueError:
            raise ValueError(f"Path is outside the project directory: {path}") from None
    return result


def _chunk_paths(
    paths: list[str], max_chars: int = 24000, overhead: int = 0
) -> list[list[str]]:
    """Split paths into chunks whose joined length stays under max_chars.

    Order-preserving: concatenating the returned chunks reproduces the input list
    exactly. A single path longer than max_chars becomes the sole entry of its own
    chunk rather than being dropped.

    Args:
        paths: Git-relative paths to chunk.
        max_chars: Maximum total character length (space-joined) per chunk.
        overhead: Extra characters counted per item, for arguments that each
            carry a fixed prefix argument (e.g. ``--cacheinfo ``).

    Returns:
        List of path chunks. Empty input returns an empty list.
    """
    chunks: list[list[str]] = []
    current: list[str] = []
    current_len = 0
    for path in paths:
        added_len = len(path) + overhead + (1 if current else 0)
        if current and current_len + added_len > max_chars:
            chunks.append(current)
            current = []
            current_len = 0
            added_len = len(path) + overhead
        current.append(path)
        current_len += added_len
    if current:
        chunks.append(current)
    return chunks


def open_repo_if_any(path: Path) -> Repo | None:
    """Open ``path`` itself as a repository, without searching parent directories.

    A plain folder inside a checkout is therefore not a repository here.

    Args:
        path: Folder to open

    Returns:
        The repository (the caller closes it), or None for a plain, broken
        or missing folder.
    """
    try:
        return _NoGcRepo(path, search_parent_directories=False)
    except (InvalidGitRepositoryError, NoSuchPathError):
        return None


def has_origin(repo: Repo) -> bool:
    """Return True if the repository has a remote named ``origin``."""
    return any(remote.name == "origin" for remote in repo.remotes)


@contextmanager
def open_repo_for_query(project_dir: Path) -> Iterator[Repo]:
    """Open a repository for a plain-value query.

    Like ``safe_repo_context``, but a missing directory or a non-repository
    raises ``ValueError`` instead of a GitPython exception.

    Yields:
        The opened repository.

    Raises:
        ValueError: If ``project_dir`` is not a git repository.
    """
    try:
        with safe_repo_context(project_dir) as repo:
            yield repo
    except (InvalidGitRepositoryError, NoSuchPathError):
        raise ValueError(f"Not a git repository: {project_dir}") from None


def _normalize_git_path(path: Path, base_dir: Path) -> str:
    """Convert a path to git-compatible format.

    Args:
        path: Path to normalize
        base_dir: Base directory to make path relative to

    Returns:
        Git-compatible path string using forward slashes
    """
    relative_path = path.relative_to(base_dir)
    return str(relative_path).replace("\\", "/")
