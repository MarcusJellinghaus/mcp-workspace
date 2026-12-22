# review-plan review log 1

## Round 1 — 2026-12-22

**Findings**:

pr_info/steps/step_1.md:109 — medium — The fresh-process fake has no route for `/repos/owner/repo/issues/5/comments`. At step 1 the view still calls `get_comments_or_raise`, so it gets a 404 and returns "Error: Issue #5 not found in owner/repo". That error contains "#5", so "the view contains `#5`" passes even though the view failed. Add a comments route (`[]`) and assert the result is a real view, not an `Error:` string.
pr_info/steps/step_6.md:23 — medium — `tests/toolset/test_github_issue_view_body_file.py` is outside `tests/github_operations/`, so the `cache_dir` fixture doesn't apply there. After step 6 the view calls `_cache_baseline` and `update_cached_issue` for real, and those reach the real `~/.mcp_coder` cache path. The issue says tests must not touch the real cache. Patch both functions in that file, or redirect `_store.get_user_app_data_dir`.
pr_info/steps/step_6.md:112 — medium — "Keep every assertion" conflicts with existing tests whose request behaviour reverses once one combined GraphQL query is always sent: `test_view_without_links_makes_no_request`, `test_view_with_keys_missing_makes_no_request`, `test_view_rate_limit_skips_further_lookups`, `test_view_only_blocking_runs_one_lookup` in `test_github_read_tools_dependencies.py`. Name which to delete and which to rewrite.
pr_info/steps/step_7.md:121 — medium — Same conflict for the sub-issue tests built on per-child lookups: `test_subissue_rate_limit_stops_lookups`, `test_subissue_lookup_error_falls_back_to_count`, `test_subissue_repository_url_error_affects_only_its_row` in `test_github_read_tools_dependencies.py`. The plan only deletes `test_work_order_rate_limit_degrades`. List these for deletion or rewriting.
pr_info/steps/step_6.md:95 — low — "+1 (editor lookup)" is ambiguous. If the editor is not on the allowlist, `_cached_login` also sends GET /user, and the login cache is cleared for every test, so the count is +2. State the editor's trust, or the expected count.
pr_info/steps/step_1.md:53 — low — The issue says to put "read the result in a later step" in the tool descriptions (plural). The plan adds it only to `github_issue_view`. Either state that this one description covers it, or add the note to the other read tools too (`github_issue_list`, `github_pr_view`, `github_subissue_list`).

**Decisions**:

tasks

- In pr_info/steps/step_1.md (around line 109), add a `/repos/owner/repo/issues/5/comments` route returning `[]` to the fresh-process fake. Change the assertion so it checks that the result is a real issue view: it must not start with `Error:`, as well as containing `#5`.
- In pr_info/steps/step_6.md (around line 23), require tests/toolset/test_github_issue_view_body_file.py to keep away from the real `~/.mcp_coder` cache. Either patch `_cache_baseline` and `update_cached_issue` in that file, or redirect `_store.get_user_app_data_dir` to a tmp path, for example with an autouse fixture.
- In pr_info/steps/step_6.md (around line 112), replace the blanket 'keep every assertion' rule with an explicit list for test_github_read_tools_dependencies.py. Say whether each of these is deleted or rewritten, and if rewritten, what it asserts under the single combined GraphQL query: `test_view_without_links_makes_no_request`, `test_view_with_keys_missing_makes_no_request`, `test_view_rate_limit_skips_further_lookups`, `test_view_only_blocking_runs_one_lookup`.
- In pr_info/steps/step_7.md (around line 121), list these sub-issue tests in test_github_read_tools_dependencies.py for deletion or rewriting next to `test_work_order_rate_limit_degrades`, with the new assertion for any that are rewritten: `test_subissue_rate_limit_stops_lookups`, `test_subissue_lookup_error_falls_back_to_count`, `test_subissue_repository_url_error_affects_only_its_row`.
- In pr_info/steps/step_6.md (around line 95), resolve the '+1 (editor lookup)' ambiguity. State whether the test editor is on the allowlist and give the exact expected request count: +1 if the editor is trusted, +2 if not, because `_cached_login` also sends GET /user after the login cache is cleared.
- In pr_info/steps/step_1.md (around line 53), add the 'read the result in a later step' note to the descriptions of the other read tools too (`github_issue_list`, `github_pr_view`, `github_subissue_list`), not only `github_issue_view`, as the issue asks for it in the tool descriptions.

**Changes**:

applied
applied
applied
applied
applied
applied
applied
