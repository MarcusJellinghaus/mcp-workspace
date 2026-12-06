# review-plan review log 1

## Round 1 — 2026-12-06

**Findings**:

`pr_info/steps/step_5.md:71` — low — The parser checks only `number` and `headRefName` before marking a closing-PR node unreadable. A node with no `state` gets `state=None` (the field is typed `str`), and `select_branch` then crashes on `state.lower()` (`step_6.md:62`). Treat a missing `state` as "unreadable" in the parser.
`pr_info/steps/step_6.md:59` — low — A linked-branch node whose `ref` is non-null but whose `repository` is null or unreadable gets the reason "other repository". The issue wants unreadable nodes listed with the reason "unreadable". Split `repository_id is None` (unreadable) from a mismatched id (other repository).
`pr_info/steps/step_9.md:25` — low — The remote collector imports `_generate_recommendations` and `_LINKED_BRANCH_BLOCKS_KEY` from `branch_status`. Those names only exist there as test-compatibility re-exports. Import them from `branch_status_recommendations`, where step 1 defines them.

**Decisions**:

tasks

- In pr_info/steps/step_5.md (~line 71), extend the closing-PR node parser so a node with a missing or non-string `state` is marked unreadable, like a missing `number` or `headRefName`. Then `select_branch` (step_6.md:62) never gets `state=None`. Add a test case for a closing-PR node without `state`.
- In pr_info/steps/step_6.md (~line 59), split the linked-branch classification. A node with a non-null `ref` but a null or unreadable `repository` (`repository_id is None`) gets the reason "unreadable". Only a readable repository id that differs from the target gets "other repository". Add a test case for the null-repository node.
- In pr_info/steps/step_9.md (~line 25), change the remote collector's imports of `_generate_recommendations` and `_LINKED_BRANCH_BLOCKS_KEY` to come from `branch_status_recommendations`, where step 1 defines them, not from the test-compatibility re-exports in `branch_status`.

**Changes**:

applied
applied
applied
applied
