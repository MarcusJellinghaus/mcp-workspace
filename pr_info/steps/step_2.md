# Step 2: Move the sub-issue test helpers into `_github_read_tools_helpers.py`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_2.md`. This is a test-only refactor: no source change, no behaviour change. Finish with all project checks passing and one commit.

## WHERE

- Modified: `tests/github_operations/_github_read_tools_helpers.py`
- Modified: `tests/github_operations/test_github_read_tools_dependencies.py`

## WHAT

Move these helpers out of `test_github_read_tools_dependencies.py` and rename them as public helpers, in the style of `make_issue`:

```python
def make_child(number: int, state: str = "open", title: str = "Title", *,
               blocked_by: int | None = None,
               repo_url: str = "https://api.github.com/repos/owner/repo",
               login: str = "owner", association: str = "OWNER") -> MagicMock: ...
def make_sub_manager(mock_manager_cls: MagicMock, children: list[MagicMock]) -> MagicMock: ...
def rate_limit_error() -> GithubException: ...
```

The bodies are unchanged from today's `_child`, `_sub_manager` and `_rate_limit`.

## HOW

- `_github_read_tools_helpers.py` gains `from github import GithubException`.
- In `test_github_read_tools_dependencies.py`:
  - delete the three local definitions;
  - import the helpers from `._github_read_tools_helpers`;
  - replace every use: `_child` → `make_child`, `_sub_manager` → `make_sub_manager`, `_rate_limit` → `rate_limit_error`.
- Drop any imports left unused.

## ALGORITHM

None (a move).

## DATA

None.

## Tests

The existing tests in `test_github_read_tools_dependencies.py` must pass unchanged in behaviour. The file shrinks by about 45 lines, which leaves room under the size limit.
