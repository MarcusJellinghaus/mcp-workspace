# Step 2 — GitHub layer: `DependenciesMixin.write_blocked_by`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md` with TDD: write
> `tests/github_operations/issues/test_dependencies_mixin.py` first, then the mixin. No toolset
> change in this step. Run pylint, pytest (`-n auto`), mypy and lint-imports; all must pass.
> Produce one commit.

## WHERE

- New: `src/mcp_workspace/github_operations/issues/dependencies_mixin.py`
- Modified: `src/mcp_workspace/github_operations/issues/manager.py` (base-class list only:
  `class IssueManager(CommentsMixin, LabelsMixin, EventsMixin, SubIssuesMixin, DependenciesMixin, BaseGitHubManager)`)
- New tests: `tests/github_operations/issues/test_dependencies_mixin.py`

## WHAT

```python
class BlockedByLink(NamedTuple):
    url: str                    # blocked issue's html_url, read after the write
    repo_full_name: str         # blocked issue's repo, "owner/repo" (from repo.full_name)
    blocker: DependencyRef      # fetched blocker: repo_full_name, number, state
    open_blockers: int | None   # issue_dependencies_summary.blocked_by after the write; None if summary is null


class DependenciesMixin:
    @log_function_call
    def write_blocked_by(
        self: "IssueManager",
        number: int,
        blocker_manager: "IssueManager",
        blocker_number: int,
        remove: bool,
    ) -> BlockedByLink | None: ...


def _fetch_labelled(manager, repo, number: int, label: str) -> Issue: ...
def _github_message(exc: GithubException) -> str: ...
```

- `self` is typed as `"IssueManager"` (import under `TYPE_CHECKING`), the same pattern
  `SubIssuesMixin` uses with `BaseGitHubManager`. This lets the pre-check call `self.list_dependencies`.
- `blocker_manager` is `self` for a blocker in the same repo.

## HOW

- No `@_handle_github_errors` (same reason as `SubIssuesMixin`: it would swallow the 404/422 text).
  Copy the explanatory comment's intent in one line.
- Reuse `_fetch_issue` by importing it from `.sub_issues_mixin`. Don't copy it.
- Rate-limit detection: `format_rate_limit_error` from `.._diagnostics`. A non-`None` result → `raise` unchanged.
- `validate_issue_number` from `.base` for both numbers.
- The PyGithub write: `blocked.add_blocked_by(blocker)` / `blocked.remove_blocked_by(blocker)`.
  It takes the `Issue` object (PyGithub uses its id) and returns `None`, but updates `blocked`'s
  attributes from the response.
- `DependencyRef` from `.types`; `repo_full_name_from_api_url` from `..base_manager` for the blocker's repo.
- Import-linter `pygithub_isolation`: PyGithub imports are allowed in this module (inside `github_operations`).

## ALGORITHM

```
validate both numbers; repo = self._get_repository(); if None: return None
b_repo = repo if blocker_manager is self else blocker_manager._get_repository()
if b_repo is None: raise ValueError(f"blocker repo {blocker_manager.repo_identifier.full_name} not found or not readable")
blocked = _fetch_labelled(self, repo, number, f"issue #{number}")
blocker = _fetch_labelled(blocker_manager, b_repo, blocker_number, f"blocker {b_repo.full_name}#{blocker_number}")
ref = DependencyRef(repo_full_name_from_api_url(blocker.repository_url), blocker.number, blocker.state)
linked = any(same repo (casefold) and number for r in self.list_dependencies(repo.full_name, number, "blocked_by"))
if linked and not remove: raise ValueError(f"#{number} is already blocked by {format_dependency_ref(ref, repo.full_name)}")
if not linked and remove: raise ValueError(f"#{number} is not blocked by {...}")
try write; except GithubException as exc: rate limit → raise; else raise ValueError(_github_message(exc)) from exc
summary = blocked.issue_dependencies_summary  # attribute, fresh after the write
return BlockedByLink(blocked.html_url, repo.full_name, ref, None if summary is None else summary.blocked_by)
```

- Importing `format_dependency_ref` from `..formatters` into this module risks a circular import,
  because `formatters` imports from the `issues` package. Import it **inside** the function, or build
  the ref text locally with the same rule (`#N` for the same repo, else `owner/repo#N`). Prefer the
  local import.
- `_fetch_labelled`:
  - `GithubException`: if it's a rate limit, `raise`; on 404 raise
    `ValueError(f"{label} not found or not readable")`; otherwise raise
    `ValueError(f"{label}: {_github_message(exc)}")`.
  - `ValueError` (a PR, or `IssueIdentityMismatchError` for a transferred issue): raise
    `ValueError(f"{label}: {exc}")`.
  - Always chain with `from exc`.
- `_github_message(exc)`: `data["message"]` plus every `errors[i]["message"]`, joined as
  `"<message>: <e1>; <e2>"`. Fall back to `str(exc)` when `data` isn't a dict or has no message.
- `issue_dependencies_summary` can be `None` (JSON null); PyGithub's annotation says non-Optional,
  so `cast(IssueDependenciesSummary | None, ...)` as `sub_issue_total` does.

## DATA

- Success → `BlockedByLink`; blocked repo unavailable → `None` (the toolset renders `repo_access_error`).
- Errors → `ValueError` with final text; rate limits and `RetryError` propagate unchanged.

## Tests (write first) — `test_dependencies_mixin.py`

Use a real `IssueManager(repo_url="https://github.com/owner/repo", github_token="t")` with mocked
`_get_repository` / `_get_issue_checked` / `list_dependencies`, like `test_sub_issues_mixin.py`.

- add: calls `add_blocked_by(blocker_issue)`; returns URL, `repo_full_name`, `DependencyRef` with
  the blocker's state, and `open_blockers` from the post-write attribute (set the attribute in the
  mocked write's `side_effect`, to prove it's read after the write).
- remove: calls `remove_blocked_by`.
- summary `None` after the write → `open_blockers is None`.
- pre-check: add when already linked → "already blocked by #X"; remove when not linked → "not blocked by #X";
  a cross-repo existing link renders `owner/other#X`; no write call in either case.
- 404 on the blocked issue → "issue #5 not found or not readable"; 404 on the blocker →
  "blocker owner/other#7 not found or not readable" (distinct messages).
- the blocker's repo is `None` → "blocker repo owner/other not found or not readable".
- PR on either side → `ValueError` naming that side; no write.
- 422 on the write with `{"message": "Validation Failed", "errors": [{"message": "limit 50"}]}` →
  `ValueError("Validation Failed: limit 50")`.
- rate-limit `GithubException` (403 with rate-limit headers, as in existing rate-limit tests) on the
  fetch and on the write propagates as `GithubException`, not `ValueError`.
- the blocked repo is `None` → returns `None`.

## Checks

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`,
`run_lint_imports_check`. Then `run_format_code` and commit.
