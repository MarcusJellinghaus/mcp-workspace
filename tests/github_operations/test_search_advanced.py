"""Tests for SearchSpec dependency qualifiers - GitHub's advanced search path.

Pure unit tests: no mocks, no server fixture.
"""

import pytest

from mcp_workspace.github_operations.search import SearchSpec


@pytest.mark.parametrize(
    "query",
    [
        "is:blocked",
        "IS:Blocking",
        "-is:blocked",
        "blocked-by:owner/repo#3",
        "blocking:5",
        "(is:blocked OR is:blocking)",
        "bug is:blocked",
    ],
)
def test_dependency_qualifier_needs_advanced_search(query: str) -> None:
    """Dependency qualifiers, negated or parenthesized, need advanced search."""
    assert SearchSpec.from_arguments(query=query).needs_advanced_search is True


@pytest.mark.parametrize(
    "query",
    ["blocked", "label:blocked", "xis:blocked", "bug", ""],
)
def test_plain_query_does_not_need_advanced_search(query: str) -> None:
    """Free text and other qualifiers mentioning "blocked" stay on plain search."""
    assert SearchSpec.from_arguments(query=query).needs_advanced_search is False


def test_parenthesized_type_suppresses_type_default() -> None:
    """A type qualifier right after "(" still counts as naming the type."""
    spec = SearchSpec.from_arguments(query="(is:pr)")

    assert spec.needs_type_default is False
    assert spec.to_query("o/r") == "repo:o/r (is:pr)"


def test_parenthesized_state_counts_as_inline_state() -> None:
    """A state qualifier right after "(" suppresses the state parameter."""
    spec = SearchSpec.from_arguments(query="(is:closed)", state="open")

    assert spec.has_inline_state is True
    assert "is:open" not in spec.to_query("o/r")


def test_advanced_query_is_wrapped_in_parentheses() -> None:
    """An OR in the advanced query stays inside the repo scope."""
    spec = SearchSpec.from_arguments(query="is:blocked OR is:blocking", labels=["x"])

    assert spec.to_query("o/r") == (
        'repo:o/r is:issue (is:blocked OR is:blocking) label:"x"'
    )


def test_plain_query_is_not_wrapped() -> None:
    """Queries off the advanced path go out unchanged, without parentheses."""
    spec = SearchSpec.from_arguments(query="bug OR crash", state="open")

    assert spec.to_query("o/r") == "repo:o/r is:issue bug OR crash is:open"


@pytest.mark.parametrize("sort", ["comments", "created", "updated", None])
@pytest.mark.parametrize("order", ["asc", "desc", None])
def test_valid_sort_and_order_accepted_on_advanced_path(
    sort: str | None, order: str | None
) -> None:
    """Every documented sort/order value passes validation."""
    spec = SearchSpec.from_arguments(query="is:blocked", sort=sort, order=order)

    assert spec.needs_advanced_search is True


def test_invalid_sort_rejected_on_advanced_path() -> None:
    """An unknown sort raises, without the "Error: " prefix."""
    with pytest.raises(ValueError, match="^Invalid sort: bogus") as exc_info:
        SearchSpec.from_arguments(query="is:blocked", sort="bogus")

    assert not str(exc_info.value).startswith("Error:")


def test_invalid_order_rejected_on_advanced_path() -> None:
    """An unknown order raises, without the "Error: " prefix."""
    with pytest.raises(ValueError, match="^Invalid order: sideways"):
        SearchSpec.from_arguments(query="blocking:5", order="sideways")


def test_invalid_sort_and_order_not_validated_on_plain_path() -> None:
    """The plain path leaves sort/order to its existing transport."""
    spec = SearchSpec.from_arguments(query="bug", sort="bogus", order="sideways")

    assert spec.needs_advanced_search is False
