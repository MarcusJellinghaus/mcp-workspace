# Step 9 — Live `github_integration` test for links in the cache

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_9.md` exactly. Use the MCP tools (see `.claude/CLAUDE.md`). Run pylint, pytest (`-n auto`) and mypy until all pass, then format. Without GitHub credentials the new test is skipped; that is fine. This step is one commit.

## WHERE

- New `tests/github_operations/test_github_issue_links_integration.py`

## WHAT

```python
pytestmark = pytest.mark.github_integration

def test_cache_links_lifecycle(github_test_setup: "GitHubTestSetup") -> None: ...
```

## HOW

- Model on `tests/github_operations/test_github_dependencies_integration.py`:
  - `github_test_setup` fixture and `IssueManager(project_dir=...)`;
  - a local `_poll(fetch, ok, timeout, interval)` copy, because GitHub reads lag writes;
  - `try/finally` closing every created issue, with `contextlib.suppress(GithubException, OSError)`;
  - same-repo links only.
- The autouse `cache_dir` fixture in `tests/github_operations/conftest.py` redirects the cache file into `tmp_path`.
- Write links with the existing manager methods:
  - `manager.add_sub_issue(parent, child)`;
  - `manager.write_blocked_by(child, manager, blocker, remove=False)`.

## ALGORITHM

```
create parent P, children C1 C2, blocker B; add C1, C2 under P; mark C1 blocked by B
poll manager._list_issues_no_error_handling(state="open") until C1 has parent == {repo, P} and P has sub_issues_total == 2
    # proves the list payload (used by the poll) carries parent_issue_url and sub_issues_summary
assert {C1, C2} ⊆ numbers of manager.list_sub_issue_refs(repo, P)
refresh_issue_in_cache(P); poll refresh_issue_in_cache(C1) until C1["blocked_by"] holds B and P's cached sub_issues hold C1 and C2
close C2; poll refresh_issue_in_cache(C2) until P's cached sub_issues show C2 "closed"  → progress 1 of 2 from the refs
```

Read P's cached entry via `_load_cache_file(_get_cache_file_path(manager.repo_identifier))["issues"][str(P)]`.

## DATA

Asserts only on `IssueRefData` dicts (`repo_full_name` casefold-equal to the repo, `number`, `state`) and on `parent == {"repo": ..., "number": P}` (repo compared casefolded).

## Checks

- Run the file once with `-n 0`. Without credentials it must be skipped, not errored.
- The default `-n auto` run stays green.

Suggested commit message: `test(issues): live test for cached sub-issue and blocked-by links`
