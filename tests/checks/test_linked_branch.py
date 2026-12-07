"""Tests for the public linked-branch check, `check_linked_branch`."""

from unittest.mock import MagicMock

import pytest

from mcp_workspace.checks.branch_status_rendering import LinkedBranchStatus
from mcp_workspace.checks.linked_branch import LinkedBranchCheck, check_linked_branch
from mcp_workspace.github_operations.issues import ClosingPRRef

_BRANCH = "255-feature"
_ISSUE = 255

_FEAT = ClosingPRRef(10, "255-feature")
_FEAT2 = ClosingPRRef(11, "255-feature")
_OTHER = ClosingPRRef(10, "255-other")
_OTHER2 = ClosingPRRef(11, "255-other2")

Fields = tuple[
    LinkedBranchStatus,
    tuple[str, ...],
    tuple[ClosingPRRef, ...],
    ClosingPRRef | None,
    ClosingPRRef | None,
]


def _fields(r: LinkedBranchCheck) -> Fields:
    """Read every field by attribute, so each one is exercised."""
    return (
        r.state,
        r.linked_branches,
        r.closing_prs,
        r.matching_closing_pr,
        r.closing_pr_candidate,
    )


@pytest.mark.parametrize(
    ("lookup_result", "expected"),
    [
        (
            (["255-feature"], []),
            (LinkedBranchStatus.OK, ("255-feature",), (), None, None),
        ),
        (
            (["255-old"], []),
            (LinkedBranchStatus.MISMATCH, ("255-old",), (), None, None),
        ),
        (
            (["255-old"], [_FEAT]),
            (LinkedBranchStatus.MISMATCH, ("255-old",), (_FEAT,), _FEAT, None),
        ),
        (
            (["255-a", "255-feature"], []),
            (LinkedBranchStatus.AMBIGUOUS, ("255-a", "255-feature"), (), None, None),
        ),
        (
            (["255-a", "255-b"], [_FEAT]),
            (LinkedBranchStatus.AMBIGUOUS, ("255-a", "255-b"), (_FEAT,), _FEAT, None),
        ),
        (
            (["255-a", "255-b"], [_OTHER]),
            (LinkedBranchStatus.AMBIGUOUS, ("255-a", "255-b"), (_OTHER,), None, None),
        ),
        (
            ([], []),
            (LinkedBranchStatus.NOT_LINKED, (), (), None, None),
        ),
        (
            ([], [_FEAT]),
            (LinkedBranchStatus.LINKED_VIA_PR, (), (_FEAT,), _FEAT, _FEAT),
        ),
        (
            ([], [_FEAT, _FEAT2]),
            (LinkedBranchStatus.LINKED_VIA_PR, (), (_FEAT, _FEAT2), _FEAT, _FEAT),
        ),
        (
            ([], [_OTHER]),
            (LinkedBranchStatus.MISMATCH, (), (_OTHER,), None, _OTHER),
        ),
        (
            ([], [_OTHER, _OTHER2]),
            (LinkedBranchStatus.MISMATCH, (), (_OTHER, _OTHER2), None, None),
        ),
        (
            None,
            (LinkedBranchStatus.UNKNOWN, (), (), None, None),
        ),
    ],
    ids=[
        "ok",
        "mismatch-linked",
        "mismatch-linked-with-matching-pr",
        "ambiguous",
        "ambiguous-with-matching-pr",
        "ambiguous-with-other-pr",
        "not-linked",
        "linked-via-pr",
        "linked-via-pr-first-match",
        "mismatch-single-pr",
        "mismatch-multiple-prs",
        "lookup-none",
    ],
)
def test_state_matrix(
    lookup_result: tuple[list[str], list[ClosingPRRef]] | None, expected: Fields
) -> None:
    manager = MagicMock()
    lookup = manager.get_linked_branch_and_closing_prs_or_none
    lookup.return_value = lookup_result

    result = check_linked_branch(manager, _ISSUE, _BRANCH)

    assert _fields(result) == expected
    lookup.assert_called_once_with(255)


def test_lookup_exception_is_unknown() -> None:
    manager = MagicMock()
    manager.get_linked_branch_and_closing_prs_or_none.side_effect = RuntimeError("boom")

    result = check_linked_branch(manager, _ISSUE, _BRANCH)

    assert _fields(result) == (LinkedBranchStatus.UNKNOWN, (), (), None, None)
