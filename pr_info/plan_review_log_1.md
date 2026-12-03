# review-plan review log 1

## Round 1 — 2026-12-03

**Findings**:

pr_info/steps/step_5.md:21 — medium — `dependency_refs` declares `kind: str`, but it forwards `kind` to `IssueManager.list_dependencies(kind: DependencyKind)` (a `Literal`). mypy rejects passing a `str` where the `Literal` is expected, so the step's mypy check fails. Type it as `DependencyKind`. Step 7 calls it with the literal `"blocked_by"`, which still works with that type.
pr_info/steps/step_6.md:41 — medium — The list-tool tests cover only "open blocker" and "no marker". The issue's acceptance requires, for each tool: no links, open blocker, closed blocker, cross-repo blocker, and PR (`null` summary). Add these `github_issue_list` cases: a closed blocker only (`blocked_by_open == 0`, `blocked_by_total > 0` → no marker, and listed under `blocked=False`) and a PR or `null` summary (no marker, counts as unblocked).
pr_info/steps/step_7.md:51 — low — The sub-issue tests have no PR / `null`-summary child case required by the acceptance list. "Child without summary" covers it only implicitly; name the `null` case explicitly.
pr_info/steps/step_5.md:40 — low — `repo_full_name(manager)` returns `str | None`, but `format_dependency_text` / `format_blocked_marker` take `base_repo: str`. Narrow it, or say which fallback to use when it is `None`; otherwise mypy fails. The same applies to step 7's `base = base or repo_full_name(manager)` at pr_info/steps/step_7.md:40.
pr_info/steps/step_10.md:12 — low — The schema-version tests test `cache.py`'s `get_all_cached_issues`, yet the plan puts them in `test_cache_dependencies.py`, the test file for `cache_dependencies.py`, which is only created in step 11. Put them in `test_cache_full_refresh.py` so tests mirror the source structure.
pr_info/steps/step_12.md:7 — low — README.md is already 731 lines and the limit is 750. Step 12 adds row-format text but its prompt leaves out `check_file_size(max_lines=750)`, which the summary requires for every step. Add the check, or tell the implementer to keep the additions within the existing lines.

**Decisions**:

tasks

- In pr_info/steps/step_5.md (around line 21), change the `dependency_refs` signature so `kind` is typed `DependencyKind`, not `str`, to match `IssueManager.list_dependencies(kind: DependencyKind)`. Step 7 can still call it with the literal "blocked_by".
- In pr_info/steps/step_6.md (around line 41), add two `github_issue_list` test cases. (a) The only blocker is closed (`blocked_by_open == 0`, `blocked_by_total > 0`): expect no marker, and the issue is listed under `blocked=False`. (b) The issue is a PR or has a `null` dependency summary: expect no marker, and it counts as unblocked.
- In pr_info/steps/step_5.md (around line 40) and pr_info/steps/step_7.md (around line 40), handle `repo_full_name(manager)` returning `str | None` before passing it to `format_dependency_text` / `format_blocked_marker`, which take `base_repo: str`. Narrow it explicitly and state the fallback for `None`, so mypy passes.
- In pr_info/steps/step_10.md (around line 12), put the schema-version tests for `cache.py`'s `get_all_cached_issues` in `test_cache_full_refresh.py`, not `test_cache_dependencies.py`, so tests mirror the source structure.
- In pr_info/steps/step_12.md (around line 7), add a `check_file_size(max_lines=750)` check on README.md to the step's prompt. State that README.md is at 731 lines and the additions must keep it within the 750-line limit.

**Changes**:

applied
applied
applied
applied
applied
applied

## Round 2 — 2026-12-03

**Findings**:

pr_info/steps/step_5.md:31 — low — `dependency_refs` repeats the rate-limit check with its own `format_rate_limit_error(exc) is not None` test. `_github_common._rate_limit_message` already does this check in the same module and also recognises `GitHubRateLimitError`. Reuse that helper instead of writing a second one.
pr_info/steps/step_6.md:43 — low — The tool tests mock `manager.list_issues`, so "listed under `blocked=False`" for a closed-only blocker or a `null` summary would only check the mock's own return value. That case (`blocked_by == 0`, `total_blocked_by > 0` kept under `blocked=False`) belongs in step 2's manager filter tests (pr_info/steps/step_2.md:56), which name only `null`/missing summaries.

**Decisions**:

tasks

- In pr_info/steps/step_5.md (around line 31), have `dependency_refs` reuse `_github_common._rate_limit_message` for rate-limit detection instead of its own `format_rate_limit_error(exc) is not None` check, so `GitHubRateLimitError` is also recognised.
- Move the filter case where only closed blockers exist (`blocked_by == 0`, `total_blocked_by > 0`, kept under `blocked=False`) into step 2's manager filter tests in pr_info/steps/step_2.md (around line 56), next to the existing `null`/missing-summary cases. In pr_info/steps/step_6.md (around line 43), keep only the tool-level assertion that no marker is shown for the closed-only and `null`-summary cases. Remove the `blocked=False` listing assertion there, since it only checks the mock.

**Changes**:

applied
applied
applied

## Round 3 — 2026-12-03

**Findings**:

`pr_info/steps/step_6.md:12` — medium — Adding the `blocked` param to `github_issue_list` changes its input schema, so `tests/toolset/test_tool_schema_snapshot.py` will fail against `tests/toolset/tool_schemas/github_issue_list.json`, which has no `blocked` property. The step's WHERE/Tests do not list that snapshot. Add it, with `"blocked": {"anyOf": [{"type": "boolean"}, {"type": "null"}], "default": null}`, so the step stays one green commit.

**Decisions**:

dismiss

**Changes**:

dismiss
