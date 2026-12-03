# review-implementation review log 1

## Round 1 — 2026-12-03

**Findings**:

`tests/github_operations/test_github_dependencies_integration.py:102` — low — The live test never checks the `(open blockers: n, may lag)` count in the add/remove replies. It only polls `get_issue`. So nothing confirms against GitHub that `issue_dependencies_summary` is refreshed by the write response, which is the basis for the "no re-read" decision. Add a polled assertion on the reply count, at least for the `add` after the "add twice" sequence.
`src/mcp_workspace/github_operations/issues/dependencies_mixin.py:177` — low — If the `list_dependencies` pre-check fails with a non-rate-limit error, the error is not labelled. For example, a 403/404 on `/dependencies/blocked_by` is shown as a bare `Error: Not Found`, unlike the labelled fetch errors. Wrap it like `_fetch_labelled` so the text names the issue it came from (e.g. `issue #N: …`).

**Decisions**:

tasks

- In tests/github_operations/test_github_dependencies_integration.py (around line 102): add a polled assertion on the `(open blockers: n, may lag)` count in the add/remove tool replies, at minimum for the `add` reply after the 'add twice' sequence, so the live test confirms that `issue_dependencies_summary` is refreshed by the write response.
- In src/mcp_workspace/github_operations/issues/dependencies_mixin.py (around line 177): when the `list_dependencies` pre-check fails with a non-rate-limit error, label the error the same way `_fetch_labelled` does, so the message names the issue it came from (e.g. `issue #N: Not Found`) rather than a bare `Error: Not Found`. Add or extend a unit test that covers the labelled error text.

**Changes**:

applied
applied
applied

## Round 2 — 2026-12-03

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
