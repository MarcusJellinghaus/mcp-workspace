"""Tests for the ``github_issue_blocked_by_add/_remove`` tools."""

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from github import GithubException

from mcp_workspace.github_operations.issues.dependencies_mixin import BlockedByLink
from mcp_workspace.github_operations.issues.types import DependencyRef
from mcp_workspace.reference_projects import ReferenceProject
from mcp_workspace.toolset.github_dependencies import ParsedBlocker, parse_blocker
from mcp_workspace.utils.repo_identifier import RepoIdentifier
from tests.conftest import ToolMap

_URL = "https://github.com/owner/repo/issues/42"
_ALLOWED = "owner/repo, owner/sibling, owner/ghe"
_NOURL = "reference project 'nourl' (no URL)"

_REFERENCE_PROJECTS = {
    "sibling": ReferenceProject(
        name="sibling",
        path=Path("/does/not/exist"),
        url="https://github.com/owner/sibling",
    ),
    "ghe": ReferenceProject(
        name="ghe", path=Path("/does/not/exist/2"), url="https://ghe.corp.com/owner/ghe"
    ),
    "nourl": ReferenceProject(name="nourl", path=Path("/does/not/exist/3"), url=None),
}


def _link(
    blocker_repo: str = "owner/repo", open_blockers: int | None = 1
) -> BlockedByLink:
    """Build a link result for blocker #5; ``open_blockers=None`` is unknown."""
    return BlockedByLink(
        _URL, "owner/repo", DependencyRef(blocker_repo, 5, "open"), open_blockers
    )


class _Managers:
    """IssueManager stand-in: a new mock per construction, in build order."""

    def __init__(self) -> None:
        self.built: list[MagicMock] = []
        self.identifier_reads: list[PropertyMock] = []
        self.link: BlockedByLink | None = _link()
        self.write_error: Exception | None = None
        self.cls: MagicMock = MagicMock()

    def __call__(self, **kwargs: Any) -> MagicMock:
        if "repo_url" in kwargs:
            ident = RepoIdentifier.from_repo_url(kwargs["repo_url"])
        else:
            ident = RepoIdentifier("owner", "repo")
        mgr = MagicMock()
        # Each MagicMock has its own class, so the property stays per mock
        reads = PropertyMock(return_value=ident)
        type(mgr).repo_identifier = reads
        mgr.write_blocked_by.return_value = self.link
        mgr.write_blocked_by.side_effect = self.write_error
        self.built.append(mgr)
        self.identifier_reads.append(reads)
        return mgr


@pytest.fixture
def managers() -> Iterator[_Managers]:
    """Patch IssueManager so every construction builds and records a new mock."""
    factory = _Managers()
    with patch(
        "mcp_workspace.github_operations.issues.IssueManager", side_effect=factory
    ) as cls:
        factory.cls = cls
        yield factory


@pytest.fixture
def ref_tools(make_tools: Callable[..., ToolMap]) -> ToolMap:
    """Tools configured with the sibling, ghe and nourl reference projects."""
    return make_tools(reference_projects=_REFERENCE_PROJECTS)


class TestParseBlocker:
    """Tests for parse_blocker."""

    @pytest.mark.parametrize(
        ("blocker", "expected"),
        [
            (5, ParsedBlocker(None, None, 5)),
            ("5", ParsedBlocker(None, None, 5)),
            ("#5", ParsedBlocker(None, None, 5)),
            (" #5 ", ParsedBlocker(None, None, 5)),
            ("owner/sibling#5", ParsedBlocker(None, "owner/sibling", 5)),
            (
                "https://github.com/owner/sibling/issues/5",
                ParsedBlocker("github.com", "owner/sibling", 5),
            ),
            (
                "https://github.com/owner/sibling/issues/5/",
                ParsedBlocker("github.com", "owner/sibling", 5),
            ),
            (
                "https://github.com/owner/sibling/issues/5#issuecomment-1",
                ParsedBlocker("github.com", "owner/sibling", 5),
            ),
            (
                "https://github.com/owner/sibling/issues/5?x=1",
                ParsedBlocker("github.com", "owner/sibling", 5),
            ),
        ],
    )
    def test_accepted(self, blocker: int | str, expected: ParsedBlocker) -> None:
        assert parse_blocker(blocker) == expected

    @pytest.mark.parametrize(
        "blocker",
        [
            0,
            -1,
            True,
            "abc",
            "#0",
            "https://github.com/owner/sibling/pull/5",
            "owner/repo#",
        ],
    )
    def test_rejected(self, blocker: int | str) -> None:
        with pytest.raises(ValueError) as excinfo:
            parse_blocker(blocker)

        assert str(excinfo.value) == (
            f"invalid blocker '{blocker}': expected N, #N, owner/repo#N or an issue URL"
        )


class TestSameRepo:
    """Same-repo blocker forms reuse the one manager."""

    @pytest.mark.parametrize("blocker", [5, "5", "#5"])
    def test_short_forms_build_one_manager_without_identity_lookup(
        self, blocker: int | str, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        ref_tools["github_issue_blocked_by_add"](number=42, blocker=blocker)

        assert len(managers.built) == 1
        manager = managers.built[0]
        manager.write_blocked_by.assert_called_once_with(42, manager, 5, False)
        managers.identifier_reads[0].assert_not_called()

    @pytest.mark.parametrize(
        "blocker",
        ["owner/repo#5", "Owner/Repo#5", "https://GitHub.com/owner/repo/issues/5"],
    )
    def test_explicit_own_repo_builds_one_manager(
        self, blocker: str, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        ref_tools["github_issue_blocked_by_add"](number=42, blocker=blocker)

        assert len(managers.built) == 1
        manager = managers.built[0]
        manager.write_blocked_by.assert_called_once_with(42, manager, 5, False)


class TestCrossRepo:
    """Blockers in another allowed repository."""

    def test_reference_project_blocker_gets_its_own_manager(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        ref_tools["github_issue_blocked_by_add"](number=42, blocker="owner/sibling#5")

        assert len(managers.built) == 2
        assert managers.cls.call_args.kwargs == {
            "repo_url": "https://github.com/owner/sibling"
        }
        managers.built[0].write_blocked_by.assert_called_once_with(
            42, managers.built[1], 5, False
        )

    def test_workspace_blocker_from_reference_project(
        self, managers: _Managers, project_dir: Path, ref_tools: ToolMap
    ) -> None:
        with patch(
            "mcp_workspace.git_operations.remotes.get_repository_identifier",
            return_value=RepoIdentifier("owner", "repo"),
        ):
            ref_tools["github_issue_blocked_by_add"](
                number=42, blocker="owner/repo#5", reference_name="sibling"
            )

        assert [c.kwargs for c in managers.cls.call_args_list] == [
            {"repo_url": "https://github.com/owner/sibling"},
            {"project_dir": project_dir},
        ]
        managers.built[0].write_blocked_by.assert_called_once_with(
            42, managers.built[1], 5, False
        )

    def test_disallowed_repo_names_allowed_and_unmatched(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        result = ref_tools["github_issue_blocked_by_add"](
            number=42, blocker="other/x#5"
        )

        assert result == (
            "Error: blocker repo github.com/other/x is not allowed; "
            f"allowed: {_ALLOWED}; can't match: {_NOURL}"
        )
        assert len(managers.built) == 1
        managers.built[0].write_blocked_by.assert_not_called()

    def test_workspace_without_origin_is_named(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        with patch(
            "mcp_workspace.git_operations.remotes.get_repository_identifier",
            return_value=None,
        ):
            result = ref_tools["github_issue_blocked_by_add"](
                number=42, blocker="other/x#5", reference_name="sibling"
            )

        assert result == (
            "Error: blocker repo github.com/other/x is not allowed; "
            "allowed: owner/sibling, owner/ghe; can't match: workspace (no GitHub "
            f"origin), {_NOURL} in reference project 'sibling'"
        )
        managers.built[0].write_blocked_by.assert_not_called()

    def test_url_on_other_host_is_rejected(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        result = ref_tools["github_issue_blocked_by_add"](
            number=42, blocker="https://ghe.corp.com/owner/ghe/issues/5"
        )

        assert result == (
            "Error: blocker URL host ghe.corp.com differs from the issue's host "
            "github.com"
        )
        assert len(managers.built) == 1
        managers.built[0].write_blocked_by.assert_not_called()

    def test_allowed_key_includes_hostname(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        """'ghe' is owner/ghe on ghe.corp.com, so owner/ghe on github.com is not it."""
        result = ref_tools["github_issue_blocked_by_add"](
            number=42, blocker="owner/ghe#5"
        )

        assert result.startswith(
            "Error: blocker repo github.com/owner/ghe is not allowed"
        )
        assert len(managers.built) == 1
        managers.built[0].write_blocked_by.assert_not_called()


class TestSelfLink:
    """The self-link check compares repository and number."""

    @pytest.mark.parametrize(
        "blocker", ["#5", "owner/repo#5", "https://github.com/owner/repo/issues/5"]
    )
    def test_self_link_is_rejected(
        self, blocker: str, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        result = ref_tools["github_issue_blocked_by_add"](number=5, blocker=blocker)

        assert result == "Error: an issue cannot block itself"
        managers.built[0].write_blocked_by.assert_not_called()

    def test_self_link_names_reference_project(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        result = ref_tools["github_issue_blocked_by_remove"](
            number=5, blocker="#5", reference_name="sibling"
        )

        assert result == (
            "Error: an issue cannot block itself in reference project 'sibling'"
        )
        managers.built[0].write_blocked_by.assert_not_called()

    def test_same_number_in_other_repo_is_not_a_self_link(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        managers.link = _link("owner/sibling")

        result = ref_tools["github_issue_blocked_by_add"](
            number=5, blocker="owner/sibling#5"
        )

        managers.built[0].write_blocked_by.assert_called_once_with(
            5, managers.built[1], 5, False
        )
        assert "cannot block itself" not in result


class TestReplies:
    """Reply texts and error rendering."""

    def test_add_reply(self, managers: _Managers, ref_tools: ToolMap) -> None:
        result = ref_tools["github_issue_blocked_by_add"](number=42, blocker="#5")

        assert result == (
            f"Marked #42 as blocked by #5 — {_URL} (open blockers: 1, may lag)"
        )

    def test_remove_reply(self, managers: _Managers, ref_tools: ToolMap) -> None:
        result = ref_tools["github_issue_blocked_by_remove"](number=42, blocker="#5")

        manager = managers.built[0]
        manager.write_blocked_by.assert_called_once_with(42, manager, 5, True)
        assert result == (
            f"Removed blocker #5 from #42 — {_URL} (open blockers: 1, may lag)"
        )

    def test_cross_repo_ref_is_qualified(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        managers.link = _link("owner/sibling")

        result = ref_tools["github_issue_blocked_by_add"](
            number=42, blocker="owner/sibling#5"
        )

        assert result == (
            f"Marked #42 as blocked by owner/sibling#5 — {_URL} "
            "(open blockers: 1, may lag)"
        )

    def test_unknown_count_is_omitted(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        managers.link = _link(open_blockers=None)

        result = ref_tools["github_issue_blocked_by_add"](number=42, blocker="#5")

        assert result == f"Marked #42 as blocked by #5 — {_URL}"

    def test_invalid_number_builds_no_manager(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        result = ref_tools["github_issue_blocked_by_add"](number=0, blocker="#5")

        assert result == "Error: invalid issue number: 0"
        managers.cls.assert_not_called()

    def test_invalid_blocker_builds_no_manager(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        result = ref_tools["github_issue_blocked_by_add"](
            number=42, blocker="abc", reference_name="sibling"
        )

        assert result == (
            "Error: invalid blocker 'abc': expected N, #N, owner/repo#N or an "
            "issue URL in reference project 'sibling'"
        )
        managers.cls.assert_not_called()

    def test_write_value_error_is_returned(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        managers.write_error = ValueError(
            "blocker owner/sibling#5 not found or not readable"
        )

        result = ref_tools["github_issue_blocked_by_add"](
            number=42, blocker="owner/sibling#5"
        )

        assert result == "Error: blocker owner/sibling#5 not found or not readable"

    def test_missing_repository_renders_access_error(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        managers.link = None

        result = ref_tools["github_issue_blocked_by_add"](number=42, blocker="#5")

        assert result == (
            "Error: Could not access repository (tried https://api.github.com)"
        )

    def test_rate_limit_renders_bucket(
        self, managers: _Managers, ref_tools: ToolMap
    ) -> None:
        managers.write_error = GithubException(
            403,
            {"message": "API rate limit exceeded"},
            {
                "x-ratelimit-remaining": "0",
                "x-ratelimit-resource": "core",
                "x-ratelimit-reset": str(int(time.time()) + 600),
            },
        )

        result = ref_tools["github_issue_blocked_by_add"](number=42, blocker="#5")

        assert "`core`" in result
        assert not result.startswith("Error:")
