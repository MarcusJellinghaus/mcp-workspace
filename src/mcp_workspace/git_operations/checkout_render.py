"""The workspace repository as ``git checkout`` sees it, for a reference copy.

``open_checkout`` opens the workspace repository with the settings a copy
needs (``core.fileMode``, the object format, the reference's object directory)
and yields a ``CheckoutRepo`` that reads the index and the ``filter``
attribute. No GitPython exception type leaves this module; git failures are
``ValueError`` naming git's stderr.
"""

from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from git import Repo

from mcp_workspace.utils.git_paths import fold_path

from .core import (
    GIT_NONINTERACTIVE_ENV,
    _chunk_paths,
    _close_repo_safely,
    open_repo_if_any,
    read_object_format,
    run_git_raw,
)
from .porcelain_parsers import UnmergedEntry, parse_ls_files_u_z

# check-attr values that name no filter driver.
_NO_DRIVER = frozenset({"unspecified", "unset", "set"})


@dataclass(frozen=True)
class IndexEntry:
    """One path in the index, all its stages taken together."""

    path: str  # index spelling
    mode: str  # stage-0 mode; the first stage's mode when conflicted
    stages: tuple[int, ...]  # all stages present; (0,) for a normal entry


@dataclass(frozen=True)
class CheckoutRepo:
    """The workspace repository plus the settings a reference copy needs."""

    repo: Repo
    file_mode: bool  # core.fileMode, unset = True
    object_format: str  # "sha1" / "sha256"
    alternates: str | None  # reference objects dir for GIT_ALTERNATE_OBJECT_DIRECTORIES

    def read_index(self) -> dict[str, IndexEntry]:
        """Read the whole index (``ls-files -s -z``).

        Returns:
            Entries keyed by ``fold_path`` of their index path, so a case
            variant finds the index spelling on Windows.

        Raises:
            ValueError: If git fails, naming its stderr.
        """
        returncode, out, err = run_git_raw(self.repo, "ls_files", "-s", "-z")
        if returncode != 0:
            raise ValueError(f"Git could not read the index: {err.strip()}")
        groups: dict[str, list[UnmergedEntry]] = defaultdict(list)
        for entry in parse_ls_files_u_z(out):
            groups[fold_path(entry.path)].append(entry)
        result: dict[str, IndexEntry] = {}
        for key, entries in groups.items():
            stage0 = next((e for e in entries if e.stage == 0), None)
            result[key] = IndexEntry(
                path=entries[0].path,
                mode=(stage0 or entries[0]).mode,
                stages=tuple(e.stage for e in entries),
            )
        return result

    def filter_drivers(self, paths: list[str]) -> dict[str, str]:
        """Find the paths whose ``filter`` attribute names a driver.

        Args:
            paths: Repo-relative forward-slash paths, matched literally.

        Returns:
            Path -> driver name, only for paths with a real driver; ``set``,
            ``unset`` and ``unspecified`` are left out.

        Raises:
            ValueError: If git fails, naming its stderr.
        """
        drivers: dict[str, str] = {}
        for chunk in _chunk_paths(paths):
            returncode, out, err = run_git_raw(
                self.repo,
                "check_attr",
                "-z",
                "filter",
                "--",
                *chunk,
                literal_paths=True,
            )
            if returncode != 0:
                raise ValueError(
                    f"Git could not read the filter attribute: {err.strip()}"
                )
            fields = out.split(b"\0")
            for i in range(0, len(fields) - 2, 3):
                value = fields[i + 2].decode("utf-8", errors="replace")
                if value not in _NO_DRIVER:
                    drivers[fields[i].decode("utf-8", errors="replace")] = value
        return drivers


def _read_file_mode(repo: Repo) -> bool:
    """Read ``core.fileMode`` as git interprets it.

    Returns:
        The setting's value; True when it is unset, git's default.

    Raises:
        ValueError: If git rejects the value or fails, naming its stderr.
    """
    returncode, out, err = run_git_raw(repo, "config", "--type=bool", "core.fileMode")
    if returncode == 0:
        return out.strip() == b"true"
    if returncode == 1 and not out.strip():
        return True
    raise ValueError(f"Git could not read core.fileMode: {err.strip()}")


@contextmanager
def open_checkout(
    project_dir: Path, alternates: str | None
) -> Iterator[CheckoutRepo | None]:
    """Open the workspace repository with the settings a reference copy needs.

    The folder itself must be the repository root; parents are not searched,
    like the other workspace tools.

    Args:
        project_dir: The workspace directory.
        alternates: The reference's objects directory, passed to git as
            ``GIT_ALTERNATE_OBJECT_DIRECTORIES`` where reference blobs are read.

    Yields:
        The opened repository, or None for a non-git workspace.

    Raises:
        ValueError: For an invalid ``core.fileMode`` or a failing
            ``git config`` / ``rev-parse``.
    """
    repo = open_repo_if_any(project_dir)
    if repo is None:
        yield None
        return
    try:
        repo.git.update_environment(**GIT_NONINTERACTIVE_ENV)
        yield CheckoutRepo(
            repo=repo,
            file_mode=_read_file_mode(repo),
            object_format=read_object_format(repo),
            alternates=alternates,
        )
    finally:
        _close_repo_safely(repo)
