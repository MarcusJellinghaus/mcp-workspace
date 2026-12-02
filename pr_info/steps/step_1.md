# Step 1 — Shared `bot_login` helper; body-editor sites use it

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` exactly.
> Write the tests first, then the implementation. Run pylint, pytest (`-n auto`) and mypy until all pass. Then run the formatter and make one commit.
> Do not touch `_pr_feedback_sources.py`, the README or the release notes; later steps cover them.

## Goal

Add one pure helper for the GitHub App bot login form, and replace the two existing inline copies with it. Behaviour does not change: the existing `body_trust` and `base_branch_trust` tests must pass unchanged.

## WHERE

- `src/mcp_workspace/github_operations/trust.py`
- `src/mcp_workspace/github_operations/issues/body_trust.py` (`_editor_login`, line ~119)
- `src/mcp_workspace/github_operations/issues/base_branch_trust.py` (`fetch_body_editor`, line ~60)
- `tests/github_operations/test_trust.py`

## WHAT

In `trust.py`:

```python
def bot_login(login: str, typename: str | None) -> str:
    """Return the allowlist form of a GraphQL author login.

    GraphQL reports a GitHub App bot by its bare slug; REST and the allowlist
    use ``<slug>[bot]``, a form no user account can take.

    Args:
        login: Author login; validation stays with the caller.
        typename: GraphQL ``__typename`` of the author; None when not selected.

    Returns:
        ``<login>[bot]`` when ``typename == "Bot"``; ``login`` unchanged when
        it is empty, already ends in ``[bot]`` (any case), or for any other
        typename.
    """
```

Also fix the module docstring: it says "Imports only ``typing``", but the module imports nothing. Change it to say the module imports nothing, so it stays cheap to import.

## HOW

- `trust.py` gets **no imports**.
- Do **not** add `bot_login` to `github_operations/__init__.py`.
- `body_trust.py`: extend the existing import to `from ..trust import bot_login, is_trusted_author, normalize_author_association`. Replace the last line of `_editor_login` with `return bot_login(login, editor.get("__typename"))`. The `_LookupFailed` checks above it stay unchanged.
- `base_branch_trust.py`: extend the existing import to `from ..trust import bot_login, is_trusted_author`. Replace the last line in the `try` block with `return bot_login(login, editor.get("__typename"))`. The `if not editor or not editor.get("login"): return None` guard stays unchanged.

## ALGORITHM

```
if typename != "Bot" or not login or login.lower().endswith("[bot]"):
    return login
return f"{login}[bot]"
```

## DATA

`str` in, `str` out. No new types.

## Tests (write first) — `tests/github_operations/test_trust.py`

- Import `bot_login` alongside the existing imports.
- Add one parametrized test, `test_bot_login`, with `(login, typename, expected)`:
  - `("x", "Bot", "x[bot]")`
  - `("x", "User", "x")`
  - `("x", "Mannequin", "x")`
  - `("x", "Organization", "x")`
  - `("x", None, "x")`
  - `("x[bot]", "Bot", "x[bot]")`
  - `("X[BOT]", "Bot", "X[BOT]")`
  - `("", "Bot", "")`
- Do not change the existing tests in `tests/github_operations/issues/test_body_trust.py` or `test_base_branch_trust.py`. They must pass as they are.

## Commit

`refactor(trust): shared bot_login helper for GraphQL bot authors`
