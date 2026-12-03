# Step 1 — Integration-test cleanup

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` exactly.
> This step only changes tests: it removes duplicate or misgrouped integration tests and adds two unit
> cases. Run pylint, pytest (`-n auto`) and mypy; all must pass. Produce one commit.

## WHERE

- `tests/github_operations/test_github_utils.py`
- `tests/github_operations/test_github_integration_smoke.py`
- `tests/github_operations/issues/test_manager_integration.py`
- `tests/github_operations/issues/test_manager.py`

## WHAT

1. `test_github_utils.py`
   - Delete the class `TestLabelsManagerIntegration` (its only test, `test_labels_manager_lifecycle`,
     duplicates `TestLabelsManagerSmoke`).
   - In `TestPullRequestManagerIntegration`, delete `test_pr_manager_lifecycle`,
     `test_manager_properties` and `test_list_pull_requests_with_filters`.
   - Keep `test_direct_instantiation` and `test_validation_failures`, but change their marker from
     `github_integration` to `git_integration` (they never call GitHub). Moving them to a new class,
     e.g. `TestPullRequestManagerValidation`, is fine.
   - Remove fixtures, imports and helpers that are now unused (e.g. a `pr_manager` / `labels_manager`
     fixture defined only for the deleted tests, the global DEBUG logging setup, cwd-based titles).
     Check with `search_files` before removing a fixture: the smoke tests may use a same-named one.
2. `test_github_integration_smoke.py`
   - Delete `TestCIResultsManagerSmoke::test_basic_api_connectivity` only. The other two tests with
     that name (PR and labels smoke classes) stay.
   - If `test_ci_analysis_workflow` doesn't assert that the result contains `"jobs"`, add that assertion.
3. `issues/test_manager_integration.py`
   - Delete `test_error_handling_without_creating_issues`. Don't touch the same-named test in
     `issues/test_branch_manager_integration.py`.
4. `issues/test_manager.py`: add the two cases that test was the only one to cover:
   - `close_issue(-1)` is rejected (follow the existing invalid-number tests in the file for the
     expected outcome: raised `ValueError` or empty `IssueData`).
   - `create_issue(title="   ")` (whitespace-only) is rejected, same pattern as the existing
     empty-title test.

## HOW

- Pure test edits; no source change.
- Keep `pyproject.toml` markers unchanged (`git_integration` already exists).

## DATA

None.

## Checks

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`,
`run_vulture_check` (unused fixtures). Then `run_format_code` and commit.
