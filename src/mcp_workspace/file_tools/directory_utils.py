"""Directory utilities for file operations.

This module provides functions for file discovery and listing with gitignore support.
We use the external igittigitt library for handling .gitignore patterns.
"""

import copy
import importlib
import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from igittigitt import IgnoreParser

from mcp_workspace.file_tools.path_utils import normalize_path, resolves_into_git_dir
from mcp_workspace.utils.git_paths import canonical_spelling, is_path_in_git_dir

if TYPE_CHECKING:
    from mcp_workspace.file_tools.file_access import (
        FileAccess as FileAccess,
    )
    from mcp_workspace.file_tools.file_access import (
        FileAccessVerification as FileAccessVerification,
    )
    from mcp_workspace.file_tools.file_access import (
        get_file_access as get_file_access,
    )
    from mcp_workspace.file_tools.file_access import (
        validate_access_rules as validate_access_rules,
    )
    from mcp_workspace.file_tools.file_access import (
        verify_file_access as verify_file_access,
    )

logger = logging.getLogger(__name__)

# Re-exported for mcp_coder, which imports from this module. file_access
# imports this module, so the names are resolved lazily on first access.
_FILE_ACCESS_EXPORTS = (
    "FileAccess",
    "FileAccessVerification",
    "get_file_access",
    "validate_access_rules",
    "verify_file_access",
)


def __getattr__(name: str) -> Any:
    """Resolve the names re-exported from ``file_access`` on first access.

    Returns:
        The named object from ``mcp_workspace.file_tools.file_access``.

    Raises:
        AttributeError: If name is not one of the re-exported names.
    """
    if name in _FILE_ACCESS_EXPORTS:
        module = importlib.import_module("mcp_workspace.file_tools.file_access")
        return getattr(module, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _resolved_relative(path: Path, project_dir: Path) -> str | None:
    """Return where a path really points, relative to the project directory.

    Returns:
        The resolved project-relative path, or None if it resolves outside the
        project or cannot be resolved.
    """
    try:
        return path.resolve().relative_to(project_dir.resolve()).as_posix()
    except (OSError, ValueError):
        return None


def _info_exclude_path(project_dir: Path) -> Path | None:
    """Locate the ``info/exclude`` file of the repository at project_dir.

    A ``.git`` file (worktree or submodule) points to the git directory with a
    ``gitdir:`` line; a worktree's git directory names the shared one in
    ``commondir``.

    Returns:
        The path of the ``info/exclude`` file to read (it need not exist), or
        None if the ``.git`` file cannot be read or has no ``gitdir:`` line.
    """
    git = project_dir / ".git"
    if git.is_file():
        try:
            lines = git.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as e:
            logger.warning("Error reading %s: %s", git, e)
            return None
        gitdirs = [line for line in lines if line.startswith("gitdir:")]
        if not gitdirs:
            return None
        # An absolute gitdir stays absolute when joined
        git = project_dir / gitdirs[0].removeprefix("gitdir:").strip()

    commondir = git / "commondir"
    if commondir.is_file():
        try:
            git = git / commondir.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as e:
            logger.warning("Error reading %s: %s", commondir, e)
            return None
    return git / "info" / "exclude"


def _load_rule_file(parser: IgnoreParser, rule_file: Path, base_dir: Path) -> None:
    """Append the rules of one rule file to parser, if the file exists.

    Args:
        parser: Parser to extend.
        rule_file: The .gitignore or info/exclude file to read.
        base_dir: Directory the file's patterns are relative to.
    """
    if not rule_file.is_file():
        logger.debug("No rule file at %s", rule_file)
        return
    try:
        parser.parse_rule_file(rule_file, base_dir=base_dir)
    except Exception as e:
        logger.warning("Error reading rule file %s: %s", rule_file, e)
        return
    logger.debug("Loaded %s (%s rules)", rule_file, len(parser.rules))


def _rules_for(directory: Path, project_dir: Path) -> IgnoreParser:
    """Build the rules in effect for the entries of a directory.

    Rules are loaded in git's precedence order, lowest first: info/exclude,
    the root .gitignore, then each .gitignore down to directory. The last
    matching rule wins. A .gitignore inside an ignored directory is not read.

    Args:
        directory: Absolute directory at or below project_dir.
        project_dir: Project root directory.

    Returns:
        A parser holding the rules in precedence order.
    """
    parser = IgnoreParser()
    exclude = _info_exclude_path(project_dir)
    if exclude is not None:
        _load_rule_file(parser, exclude, project_dir)
    _load_rule_file(parser, project_dir / ".gitignore", project_dir)

    current = project_dir
    for part in directory.relative_to(project_dir).parts:
        current /= part
        # Git never descends into an ignored directory
        if parser.match(current):
            break
        _load_rule_file(parser, current / ".gitignore", current)
    return parser


def _matches_rules(path: str, project_dir: Path) -> bool:
    """Check one spelling of a path against the rules of its ancestor chain.

    A missing path is judged as the directory it would be, so the answer does
    not reveal whether it exists. igittigitt releases differ on whether a
    missing path is a directory, so it is matched against rules that apply to
    files and directories alike, which is the directory judgement on every
    release.

    Returns:
        True if the rules ignore the path; False for the project root and for
        a path that leaves project_dir.
    """
    base = Path(os.path.normpath(project_dir))
    full = Path(os.path.normpath(base / path))
    if full == base or not full.is_relative_to(base):
        return False
    parser = _rules_for(full.parent, base)
    if os.path.lexists(full):
        return parser.match(full)
    return _as_directory_rules(parser).match(full)


def _as_directory_rules(parser: IgnoreParser) -> IgnoreParser:
    """Copy parser so directory-only rules (``build/``) also match files.

    A path matched against the copy gets the answer it would get as a
    directory, whatever the installed igittigitt release assumes for a path
    that does not exist.

    Returns:
        A new parser holding widened copies of parser's rules, in order.
    """
    widened = IgnoreParser()
    for rule in parser.rules:
        rule_copy = copy.copy(rule)
        rule_copy.match_file = True
        widened.rules.append(rule_copy)
    return widened


def is_path_gitignored(path: str, project_dir: Path) -> bool:
    """Check if a path is gitignored.

    Checks both whether the path is inside a .git directory and whether git's
    rules ignore it: .git/info/exclude, the root .gitignore and every deeper
    .gitignore on the way to the path. The rules are tried on the path as
    spelled, on its canonical spelling, and on the location it resolves to, so
    a link into an ignored location counts as ignored.

    Works on non-existent paths (e.g., blocking save_file to a new *.log path).
    A missing path is judged as the directory it would be, whatever the
    installed igittigitt release assumes.

    Args:
        path: Relative path to check (relative to project_dir).
        project_dir: Project root directory.

    Returns:
        True if the path should be considered ignored.
    """
    if is_path_in_git_dir(path):
        return True

    if resolves_into_git_dir(project_dir / path, project_dir):
        return True

    return any(
        _matches_rules(spelling, project_dir)
        for spelling in _spellings(path, project_dir)
    )


def _spellings(path: str, project_dir: Path) -> set[str]:
    """Return the spellings of a path that rules are checked against.

    Args:
        path: Relative path (relative to project_dir).
        project_dir: Project root directory.

    Returns:
        The path as spelled, its canonical spelling, and the location it
        resolves to when that is inside the project.
    """
    spellings = {path, canonical_spelling(path)}
    resolved = _resolved_relative(project_dir / path, project_dir)
    if resolved is not None:
        spellings.add(resolved)
    return spellings


def _discover_files(
    directory: Path, project_dir: Path, skip: Callable[[Path], bool] | None = None
) -> list[str]:
    """Discover all files recursively, excluding the .git directory.

    Args:
        directory: Absolute directory to walk.
        project_dir: Project root directory.
        skip: Optional predicate called with the absolute path of every
            subdirectory and file; a skipped directory is never entered and a
            skipped file is not returned.

    Returns:
        List of file paths relative to project_dir, forward-slash separated
        on every platform; this is the enforcement point for all listing and
        search tools.
    """
    discovered_files = []

    for root, dirs, files in os.walk(directory):
        root_path = Path(root)

        # Skip .git directories
        dirs[:] = [
            d
            for d in dirs
            if not is_path_in_git_dir(d) and not (skip and skip(root_path / d))
        ]

        try:
            rel_root = root_path.relative_to(project_dir)
        except ValueError:
            continue

        for file in files:
            # A .git file marks a worktree or submodule
            if is_path_in_git_dir(file):
                continue
            if skip and skip(root_path / file):
                continue
            rel_file_path = rel_root.joinpath(file).as_posix()
            discovered_files.append(rel_file_path)

    return discovered_files


def _gitignore_skip(start: Path, project_dir: Path) -> Callable[[Path], bool]:
    """Build a skip predicate for a top-down walk from start.

    Each directory's rules are its parent's rules plus its own .gitignore. A
    directory without a .gitignore shares its parent's parser; one with a
    .gitignore gets a copy, so siblings never share rules.

    Args:
        start: Absolute directory the walk starts at. When it is itself
            ignored, every entry below it is reported as ignored.
        project_dir: Project root directory.

    Returns:
        A predicate that is True for an entry the rules ignore, or for a
        symlink that points into an ignored location.
    """
    parsers = {start: _rules_for(start, project_dir)}

    def parser_for(directory: Path) -> IgnoreParser:
        # The walk is top-down, so the parent is already known
        if directory not in parsers:
            parent = parser_for(directory.parent)
            parsers[directory] = parent
            gitignore = directory / ".gitignore"
            if gitignore.is_file():
                parser = IgnoreParser()
                parser.rules = list(parent.rules)
                _load_rule_file(parser, gitignore, directory)
                parsers[directory] = parser
        return parsers[directory]

    def skip(path: Path) -> bool:
        if parser_for(path.parent).match(path):
            return True
        return path.is_symlink() and is_path_gitignored(
            path.relative_to(project_dir).as_posix(), project_dir
        )

    return skip


def list_files(
    directory: str | Path, project_dir: Path, use_gitignore: bool = True
) -> list[str]:
    """List all files in a directory and its subdirectories with optional gitignore filtering.

    Args:
        directory: Directory to list files from
        project_dir: Project directory path
        use_gitignore: Whether to apply gitignore filtering

    Returns:
        List of file paths

    Raises:
        ValueError: If project_dir is None
        FileNotFoundError: If the directory does not exist
        NotADirectoryError: If the path is not a directory
    """
    # Validate project_dir parameter
    if project_dir is None:
        raise ValueError("Project directory cannot be None")

    abs_path, rel_path = normalize_path(str(directory), project_dir)

    if not abs_path.exists():
        raise FileNotFoundError(f"Directory '{directory}' does not exist")

    if not abs_path.is_dir():
        raise NotADirectoryError(f"Path '{directory}' is not a directory")

    try:
        if not use_gitignore:
            files = _discover_files(abs_path, project_dir)
        elif is_path_gitignored(rel_path, project_dir):
            files = []
        else:
            files = _discover_files(
                abs_path, project_dir, _gitignore_skip(abs_path, project_dir)
            )
        logger.debug("Discovered %s files in %s", len(files), rel_path)
        return files

    except Exception as e:
        logger.error("Error listing files in directory %s: %s", rel_path, str(e))
        raise
