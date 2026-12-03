"""Tests for GitHub's advanced search path: SearchSpec and its transport.

No server fixture; the transport tests mock only the PyGithub requester.
"""

from typing import Any
from unittest.mock import MagicMock

import pytest

from mcp_workspace.github_operations.search import SearchSpec, search_issues_advanced


def _search_payload(number: int) -> dict[str, Any]:
    return {
        "number": number,
        "title": f"Item {number}",
        "state": "open",
        "url": f"https://api.github.com/repos/o/r/issues/{number}",
        "repository_url": "https://api.github.com/repos/o/r",
        "labels": [],
    }


def _client(requester: MagicMock) -> MagicMock:
    client = MagicMock()
    client.requester = requester
    return client


def test_advanced_transport_sends_advanced_search_param() -> None:
    """One GET to /search/issues carries q, advanced_search, sort and order."""
    requester = MagicMock()
    requester.requestJsonAndCheck.return_value = (
        {},
        {"total_count": 1, "items": [_search_payload(7)]},
    )

    results = search_issues_advanced(
        _client(requester), "repo:o/r (is:blocked)", "updated", "asc"
    )
    items = list(results)

    assert [item.number for item in items] == [7]
    assert results.totalCount == 1
    requester.requestJsonAndCheck.assert_called_once()
    call = requester.requestJsonAndCheck.call_args
    assert call.args[0] == "GET"
    assert call.args[1] == "/search/issues"
    params = call.kwargs["parameters"]
    assert params["q"] == "repo:o/r (is:blocked)"
    assert params["advanced_search"] == "true"
    assert params["sort"] == "updated"
    assert params["order"] == "asc"


def test_advanced_transport_omits_unset_sort_and_order() -> None:
    """Without sort/order, neither parameter is sent."""
    requester = MagicMock()
    requester.requestJsonAndCheck.return_value = ({}, {"total_count": 0, "items": []})

    assert not list(search_issues_advanced(_client(requester), "q", None, None))

    params = requester.requestJsonAndCheck.call_args.kwargs["parameters"]
    assert "sort" not in params
    assert "order" not in params
    assert params["advanced_search"] == "true"


def test_advanced_transport_sends_per_page() -> None:
    """per_page goes out as a string parameter."""
    requester = MagicMock()
    requester.requestJsonAndCheck.return_value = ({}, {"total_count": 0, "items": []})

    assert not list(
        search_issues_advanced(_client(requester), "q", None, None, per_page=100)
    )

    params = requester.requestJsonAndCheck.call_args.kwargs["parameters"]
    assert params["per_page"] == "100"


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
