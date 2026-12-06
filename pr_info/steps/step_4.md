# Step 4 — Branch head and compare helpers on `BaseGitHubManager`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_4.md`. Add `BranchHead`, `get_branch_head` and `get_behind_by` to `BaseGitHubManager`, next to `get_default_branch`. They raise on failure; callers absorb errors. Tests first, then code, all checks, one commit.

## WHERE

- `src/mcp_workspace/github_operations/base_manager.py`
- New test: `tests/github_operations/test_base_manager_branch_head.py`

## WHAT

```python
class BranchHead(NamedTuple):
    """Head commit of a branch on GitHub."""
    sha: str
    committed_at: datetime | None   # committer date, UTC

class BaseGitHubManager:
    def get_branch_head(self, branch: str) -> BranchHead: ...
    def get_behind_by(self, base: str, branch: str) -> int: ...
```

Add `"BranchHead"` to `__all__`.

## HOW

- Same pattern as `get_default_branch`: `repo = self._get_repository()`; `None` → `raise ValueError("Repository not accessible")`.
- No `@_handle_github_errors`: `GithubException`, `RetryError` propagate.
- Docstrings state the raises (`ValueError`, plus `GithubException` from PyGithub with `# noqa: DOC502` as elsewhere).

## ALGORITHM

```
get_branch_head:
  commit = repo.get_branch(branch).commit
  date = commit.commit.committer.date if commit.commit.committer else None
  if date is not None: date = date.replace(tzinfo=UTC) if date.tzinfo is None else date.astimezone(UTC)
  return BranchHead(commit.sha, date)
get_behind_by:
  return int(repo.compare(base, branch).behind_by)   # Comparison is lazy: attribute read happens here
```

## DATA

`BranchHead(sha, committed_at)`; `int` commits the branch is behind `base`.

## Tests (write first)

`tests/github_operations/test_base_manager_branch_head.py` (mock `_get_repository`; build manager like other base-manager tests, e.g. with `repo_url` and a patched token):
- `get_branch_head` returns sha and a UTC committer date; naive date gets UTC; missing committer → `committed_at=None`.
- `get_behind_by` returns `compare(...).behind_by`; called as `compare(base, branch)`.
- `_get_repository()` returns `None` → `ValueError` for both.
- `GithubException` from `get_branch` / `compare` propagates.

## Commit

`feat(github_operations): branch head and behind-by helpers`
