# Step 3: Split `blocked_markers` into `blocker_lookups` plus a wrapper

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_3.md`. Use TDD: write `tests/github_operations/test_blocker_lookups.py` first, then refactor `src/mcp_workspace/toolset/_github_common.py`. `github_subissue_list` output must stay byte-identical: the existing sub-issue tests must pass untouched. Finish with all project checks passing and one commit.

## WHERE

- Modified: `src/mcp_workspace/toolset/_github_common.py`
- New: `tests/github_operations/test_blocker_lookups.py`

## WHAT

```python
class BlockerLookup(NamedTuple):
    """Blocker data of one sub-issue row."""
    open_count: int                         # open blockers per the summary; 0 for closed children
    refs: "list[DependencyRef] | None"      # None when not looked up, skipped after a rate limit, or failed

def blocker_lookups(
    manager: "IssueManager", children: list[Any]
) -> tuple[list[BlockerLookup], bool]: ...  # (one lookup per child, rate_limited)

def blocked_markers(manager: "IssueManager", children: list[Any]) -> list[str]: ...  # unchanged signature
```

## HOW

- `blocker_lookups` contains today's loop from `blocked_markers` minus the formatting:
  - the same lazy imports (`repo_full_name_from_api_url`, `dependency_summary`);
  - the same rate-limit stop and the same per-row failure handling;
  - it returns the `stopped` flag as `rate_limited`.
- `blocked_markers` becomes a wrapper:
  - when no lookup has `open_count > 0`, it returns `[""] * len(children)` without resolving the base repo (the existing test asserts that `_get_repository` is not called);
  - otherwise it resolves `base = repo_full_name(manager) or manager.repo_identifier.full_name` and maps each lookup to `format_blocked_marker(...)`, or to `""` when `open_count <= 0`.
- `DependencyRef` stays a `TYPE_CHECKING` import. PyGithub stays lazy.

## ALGORITHM

```
for child in children:
    n = (dependency_summary(child).blocked_by_open or 0) if child.state == "open" else 0
    if n <= 0: append(BlockerLookup(0, None)); continue
    refs = None if stopped else try dependency_refs(child repo, number, "blocked_by")
           (rate limit -> stopped = True; any other error -> refs None)
    append(BlockerLookup(n, refs))
return lookups, stopped
```

## DATA

`(list[BlockerLookup], bool)`, where the list is in the order of `children`.

## Tests (`tests/github_operations/test_blocker_lookups.py`)

Use `make_child`, `make_sub_manager` and `rate_limit_error` from `._github_read_tools_helpers`. Build the manager with `make_sub_manager(MagicMock(), children)` and call `blocker_lookups` directly.

- An unblocked child and a closed child give `BlockerLookup(0, None)` with no request; the flag is `False`.
- A blocked open child gives `BlockerLookup(1, [ref])`; the flag is `False`.
- A lookup error (404) gives `refs=None` and the next child is still looked up; the flag is `False`.
- On a rate limit, the first child gets `refs=None`, the second is not looked up, and the flag is `True`.
