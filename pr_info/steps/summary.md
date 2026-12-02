# Summary — Trust: report GitHub App bot logins as `<slug>[bot]` from GraphQL review sources (#439)

## Problem

`trusted_commenters` matching (`is_trusted_author`) compares login strings only. REST sources report a GitHub App bot as `<slug>[bot]`, and the body-editor GraphQL sites add `[bot]` themselves when `__typename == "Bot"`. `fetch_review_data` selects `author { login }` without `__typename`, so review-thread comments and `latestOpinionatedReviews` come back with the bare `<slug>`. As a result, one bot needs two allowlist entries, and the README rule ("include the `[bot]` suffix") is wrong for `check_branch_status`.

## Fix

Report GraphQL bot authors as `<slug>[bot]` everywhere, using one shared helper:

- Selecting `author { __typename login }` in both places in the `fetch_review_data` query.
- Applying the suffix in `_parse_thread_nodes` and `_parse_changes_requested`.
- Replacing the two inline suffix copies (`_editor_login`, `fetch_body_editor`) with the same helper.

`is_trusted_author` is unchanged, and callers (including mcp-coder) need no code change.

## Architectural / design changes

- **New pure helper** `bot_login(login: str, typename: str | None) -> str` in `github_operations/trust.py`, the module that already holds the trust rule.
  - Returns `<login>[bot]` only when `typename == "Bot"`.
  - Returns `login` unchanged when `login` is empty, when it already ends in `[bot]` (case-insensitive), or for any other or missing typename.
  - `trust.py` stays import-free.
  - Not exported from `github_operations/__init__.py`.
- **Single source of the bot-login rule:** four call sites use the helper. Each site keeps its own login validation, because the sites differ:
  - `_editor_login` raises `_LookupFailed` for a missing, non-string or blank login.
  - `fetch_body_editor` returns `None` for a falsy login.
  - The feedback parsers map a null author to `""`, which stays `""`.
- **One private extractor** `_author_login(node) -> str` in `_pr_feedback_sources.py`. Both feedback parsers share it, so the null-author handling and the bot rule exist once in that module.
- **No cache version bump:** `PRS_CACHE_VERSION` is deliberately unchanged. The PR cache file is shared by every install on the machine. Stale bare logins in cached `feedback` entries expire within `MAX_AGE` (6 h). This is an accepted risk.
- **Visible change:** `check_branch_status`, mcp-coder's `check-branch-status` CLI and mcp-coder PR-health show `x[bot]` instead of `x` as the author of bot review threads and changes-requested reviews. A bare allowlist entry for a bot stops matching them. This is intended, and there is no migration step.

## Files modified

| File | Change |
|---|---|
| `src/mcp_workspace/github_operations/trust.py` | add `bot_login`; fix module docstring ("imports nothing") |
| `src/mcp_workspace/github_operations/issues/body_trust.py` | `_editor_login` uses `bot_login` |
| `src/mcp_workspace/github_operations/issues/base_branch_trust.py` | `fetch_body_editor` uses `bot_login` |
| `src/mcp_workspace/github_operations/_pr_feedback_sources.py` | query selects `__typename` twice; add `_author_login`; both parsers use it |
| `tests/github_operations/test_trust.py` | parametrized `bot_login` table |
| `tests/github_operations/test_pr_feedback_mixin.py` | parser test, query assertion, end-to-end trust test |
| `README.md` | "GitHub configuration" and "Commenter trust": bot allowlist form |
| `docs/release-notes.md` | new top entry for #439 |

No files or folders are created apart from these `pr_info/steps/` files.

## Steps

1. [step_1.md](./step_1.md) — shared `bot_login` helper; body-editor sites use it (refactor, no behaviour change).
2. [step_2.md](./step_2.md) — feedback query selects `__typename`; parsers report `<slug>[bot]` (the fix).
3. [step_3.md](./step_3.md) — README and release notes.

## Checks (every step)

- `mcp__mcp-tools-py__run_pylint_check`
- `mcp__mcp-tools-py__run_pytest_check` with `extra_args: ["-n", "auto"]`
- `mcp__mcp-tools-py__run_mypy_check`
- `mcp__mcp-tools-py__run_format_code` before the commit

All must pass. Each step is exactly one commit.
