# Step 8 — `SearchSpec`: dependency qualifiers

## LLM prompt

> Read `pr_info/steps/summary.md` and this file (`pr_info/steps/step_8.md`).
> Implement step 8 only, test first. Pure query construction — no transport change yet.
> Run pylint, pytest (`-n auto`), mypy and lint-imports; all must pass. Produce exactly one commit.

## WHERE

- `src/mcp_workspace/github_operations/search.py`
- Tests: new `tests/github_operations/test_search_advanced.py` (keep `test_search.py` passing).

## WHAT

```python
_TOKEN_START = r"(?:^|[\s(])"

@dataclass
class SearchSpec:
    ...
    needs_advanced_search: bool

    @classmethod
    def from_arguments(cls, query, state=None, labels=None, assignee=None,
                       sort: str | None = None, order: str | None = None) -> "SearchSpec": ...
```

## HOW

- The type-default and inline-state regexes use `_TOKEN_START` instead of `(?:^|\s)`, so `(is:pr)` / `(is:closed)` count.
- `needs_advanced_search = bool(re.search(_TOKEN_START + r"-?(?:is:(?:blocked|blocking)|blocked-by:|blocking:)", query, re.IGNORECASE))`.
- Sort/order validated **only** when `needs_advanced_search`: sort in `("comments", "created", "updated")`, order in `("asc", "desc")`; `ValueError` with the style of the existing messages (no `Error:` prefix).
- `to_query`: when `needs_advanced_search` and the query is non-empty, append `f"({self.query})"` instead of the raw query.
- Update the class docstring (`needs_advanced_search` attribute).

## ALGORITHM

```
parts = [f"repo:{repo}"] (+ "is:issue" if needs_type_default)
parts.append(f"({query})" if needs_advanced_search and query else query)
state / labels / assignee as today
```

## DATA

`SearchSpec` with the new boolean flag; `to_query` returns a string.

## Tests

- Detection true for `is:blocked`, `IS:Blocking`, `-is:blocked`, `blocked-by:owner/repo#3`, `blocking:5`, `(is:blocked OR is:blocking)`; false for `blocked`, `label:blocked`, `xis:blocked`.
- `(is:pr)` suppresses the type default; `(is:closed)` counts as inline state.
- `to_query` for `is:blocked OR is:blocking` with a label → `repo:o/r is:issue (is:blocked OR is:blocking) label:"x"`.
- Non-advanced query: output unchanged (no parentheses).
- Invalid sort/order raise only on the advanced path; on a plain query they are not validated here.
