# Summary: replace `IssueManager.get_issue` with `find_issue` / `get_issue_or_raise` (#536)

## Goal

A caller can always tell "the issue doesn't exist" from "GitHub could not be read".

`get_issue` returns an empty issue (`number == 0`) for both. In the issue cache's
full refresh this drops cached session issues on a 5xx or network error.

## Architectural / design changes

- **Read contract.** Two issue reads remain, both already implemented in
  `issues/issue_reads_mixin.py`:

  | Method | Issue missing | Other failure |
  |---|---|---|
  | `find_issue` | `None` | raises |
  | `get_issue_or_raise` | raises | raises |

- **Sentinel removed for reads.** `number == 0` no longer means "read failed or
  missing". The write methods keep their empty-issue default (out of scope).
- **Error handling moves to the callers.** Each caller already has, or keeps, its
  own `try`. Callers that never raise today still never raise.
- **`IssueIdentityMismatchError`** (a `ValueError`) keeps its own handler, before
  any broad `except`.
- **Public API break.** `IssueManager.get_issue` is deleted.
- No new modules, helpers, wrappers or aliases.

## Caller decisions

| Caller | Method | Missing | Failed read |
|---|---|---|---|
| `_put_back_session_issues` | `find_issue` | drop, INFO | keep cached, WARNING |
| `_fetch_additional_issues` | `find_issue` | keep cached, DEBUG | keep cached + old stamp, WARNING |
| `_reread_keys` | `find_issue` | drop, INFO (new) | keep cached + old stamp, WARNING |
| `_fetch_issue_data` | `find_issue` | `None` | `None`, WARNING |
| `resolve_base_branch` | `find_issue` | no issue data | no issue data, DEBUG |
| `_collect_issue_context` | `find_issue` | no issue data | no issue data, DEBUG |
| `transition_issue_label` | `get_issue_or_raise` | `False` | `False` |
| `github_issue_edit` read-back | `find_issue` | today's text | "could not be read" text |

Rate limits still reach the callers that handle them today.

## Testing approach

- Each caller gets one parametrized test for "missing" and "5xx or network error"
  through a **real** `IssueManager` over a mocked repository
  (`make_issue_manager()` in `tests/github_operations/_issue_test_helpers.py`,
  or the `mock_issue_manager` fixture). Convert an existing test where one covers
  the case already.
- Existing mocked tests: switch `get_issue` to `find_issue`, and a `number == 0`
  return value to `None`. Don't rewrite them.
- An unconfigured `find_issue` on a mock returns a Mock that a broad `except` can
  hide, and an old `get_issue.assert_not_called()` passes without testing
  anything. Switch every one.
- PyGithub's `repo.get_issue` / `_repository.get_issue` mocks **stay**. No blanket
  rename.

## Steps

1. [Cache: session and additional issue reads](step_1.md) (fixes the bug)
2. [Cache: re-read of cached issues](step_2.md)
3. [Base branch detection in `git_operations`](step_3.md)
4. [`resolve_base_branch`](step_4.md)
5. [Branch status](step_5.md)
6. [Label transition](step_6.md)
7. [`github_issue_edit` read-back](step_7.md)
8. [Delete `get_issue`, release note](step_8.md)

`get_issue` stays until step 8, so every step is green on its own.

## Files

No source or test files are created or removed. Created: `pr_info/steps/*.md`.

### Source (`src/mcp_workspace/`)

| File | Step |
|---|---|
| `github_operations/issues/cache.py` | 1 |
| `github_operations/issues/cache_dependencies.py` | 2 |
| `git_operations/base_branch.py` | 3 |
| `github_operations/base_branch.py` (docstrings) | 3 |
| `toolset/_github_common.py` | 4 |
| `checks/branch_status.py` | 5 |
| `github_operations/issues/labels_mixin.py` | 6 |
| `toolset/github_write.py` | 7 |
| `github_operations/issues/manager.py` | 8 |
| `github_operations/issues/issue_reads_mixin.py` (docstrings) | 8 |

### Docs

- `docs/release-notes.md` (step 8)

### Tests (`tests/`)

- Step 1, 2: `github_operations/issues/test_cache_*.py`,
  `github_operations/issues/_sub_issue_cache_helpers.py`
- Step 3: `git_operations/test_base_branch_source.py`,
  `github_operations/test_base_branch.py`
- Step 4: `test_server_get_base_branch.py`
- Step 5: `checks/test_branch_status*.py`
- Step 6: `github_operations/issues/test_labels_mixin.py`
- Step 7: `github_operations/test_github_write_tools_issue_edit.py`,
  `..._reference.py`, `..._body_file.py`
- Step 8: `github_operations/issues/test_manager.py`,
  `test_manager_base_branch.py`, `test_manager_issue_reads.py`,
  `test_raising_reads.py`, `test_manager_integration.py`,
  `github_operations/test_github_dependencies_integration.py`

## Constraints

- File limit 750 lines: `cache.py` (736), `github_write.py` (731),
  `branch_status.py` (714) are close.
- Don't use `_get_issue_no_error_handling` in the cache: it rejects pull request
  numbers.

## Note for the PR merge (not an implementation step)

The merge waits until the tool environments have the `mcp_coder` version with
MarcusJellinghaus/mcp_coder#2037. At planning time the project `.venv`'s
`mcp_coder` had no `.get_issue(` call.
