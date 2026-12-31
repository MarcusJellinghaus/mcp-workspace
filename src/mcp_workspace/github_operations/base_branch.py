"""Base-branch detection that builds its own GitHub managers.

``detect_base_branch`` / ``detect_base_branch_with_source`` here build
``PullRequestManager`` and ``IssueManager`` from ``project_dir`` and delegate
to the same-named functions in ``git_operations.base_branch``. Those do not
build managers: without them they skip the issue and PR steps.

Detection order: the issue's ``### Base Branch`` section → open PR base →
merge-base (with the origin probe) → default branch.

A malformed Base Branch section is skipped and detection falls back to the
next source. The issue is fetched via ``IssueManager.find_issue``, so the Base
Branch trust rules apply. For caller-supplied ``issue_data`` the fallback
relies on every ``IssueData`` producer setting ``base_branch=None`` when
``base_branch_error`` is set.
"""

import logging
from pathlib import Path

from mcp_workspace.git_operations.base_branch import BaseBranchSource
from mcp_workspace.git_operations.base_branch import (
    detect_base_branch_with_source as _low_level_detect_with_source,
)
from mcp_workspace.git_operations.branch_queries import (
    extract_issue_number_from_branch,
    get_current_branch_name,
)

from .issues import IssueData, IssueManager
from .pr_manager import PullRequestManager

logger = logging.getLogger(__name__)


def _build_managers(
    project_dir: Path, current_branch: str, issue_data: IssueData | None
) -> tuple[PullRequestManager | None, IssueManager | None]:
    """Build the managers detection needs; one that fails to build is None.

    The ``IssueManager`` is built only when ``issue_data`` is None and the
    branch name carries an issue number — otherwise it would never be used.

    Args:
        project_dir: Path to git repository
        current_branch: Resolved current branch name
        issue_data: Caller-supplied issue data, if any

    Returns:
        ``(pr_manager, issue_manager)``; each is None if not needed or if
        building it failed (e.g. no GitHub token).
    """
    pr_manager: PullRequestManager | None = None
    try:
        pr_manager = PullRequestManager(project_dir)
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.debug("PR manager unavailable: %s", e)

    issue_manager: IssueManager | None = None
    if (
        issue_data is None
        and extract_issue_number_from_branch(current_branch) is not None
    ):
        try:
            issue_manager = IssueManager(project_dir=project_dir)
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.debug("Issue manager unavailable: %s", e)

    return pr_manager, issue_manager


def detect_base_branch_with_source(
    project_dir: Path,
    current_branch: str | None = None,
    issue_data: IssueData | None = None,
) -> tuple[str, BaseBranchSource] | None:
    """Detect the base branch and its source, building the GitHub managers.

    Unlike ``git_operations.base_branch.detect_base_branch_with_source``,
    this builds ``PullRequestManager`` / ``IssueManager`` from
    ``project_dir``; a manager that can't be built is skipped.

    Detection order: issue ``### Base Branch`` → PR base → merge-base
    (origin probe) → default branch. A malformed Base Branch section is
    skipped and detection falls back. The issue is fetched via
    ``IssueManager.find_issue``, so Base Branch trust rules apply.

    Args:
        project_dir: Path to git repository
        current_branch: Current branch name (auto-detected if None)
        issue_data: Pre-fetched issue data (optional). The malformed-section
            fallback relies on its producer setting ``base_branch=None``
            when ``base_branch_error`` is set. When given, no
            ``IssueManager`` is built.

    Returns:
        ``(branch_name, source)``, or None on detached HEAD or if every
        detection step fails.
    """
    if current_branch is None:
        current_branch = get_current_branch_name(project_dir)
    if current_branch is None:
        logger.debug("Cannot detect base branch: no current branch (detached HEAD?)")
        return None

    pr_manager, issue_manager = _build_managers(project_dir, current_branch, issue_data)
    return _low_level_detect_with_source(
        project_dir,
        current_branch=current_branch,
        issue_data=issue_data,
        pr_manager=pr_manager,
        issue_manager=issue_manager,
    )


def detect_base_branch(
    project_dir: Path,
    current_branch: str | None = None,
    issue_data: IssueData | None = None,
) -> str | None:
    """Detect the base branch, building the GitHub managers.

    Same detection as ``detect_base_branch_with_source`` in this module,
    returning only the branch name. Unlike
    ``git_operations.base_branch.detect_base_branch``, this builds the
    managers from ``project_dir``.

    Detection order: issue ``### Base Branch`` → PR base → merge-base
    (origin probe) → default branch. A malformed Base Branch section is
    skipped and detection falls back; for caller-supplied ``issue_data``
    this relies on its producer setting ``base_branch=None`` when
    ``base_branch_error`` is set. The issue is fetched via
    ``IssueManager.find_issue``, so Base Branch trust rules apply.

    Args:
        project_dir: Path to git repository
        current_branch: Current branch name (auto-detected if None)
        issue_data: Pre-fetched issue data (optional)

    Returns:
        Branch name, or None if detection fails.
    """
    result = detect_base_branch_with_source(
        project_dir, current_branch=current_branch, issue_data=issue_data
    )
    return result[0] if result else None
