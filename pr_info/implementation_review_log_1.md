# review-implementation review log 1

## Round 1 — 2026-12-15

**Findings**:

tests/cli/test_verify_formatting_github.py:569 — medium — The GITHUB invariant test has no error-severity check in either input. `_rows_from_facts`, `_protection_rows`, `run_permission_probes` and `_classify_permission_response` only build warning-severity rows, so the test only ever checks that two empty sets are equal. It would still pass if `format_github_section` returned no rows, or if every row were marked `[WARN]`. Fix: add a failed error-severity row from a real producer (e.g. a failed `token_configured` / `authenticated_user` from `verify_github` in `verification.py`). Then assert that it renders `[ERR]` and that the warning rows don't.

**Decisions**:

tasks

- Strengthen the GITHUB invariant test at tests/cli/test_verify_formatting_github.py:569. As written, every row it feeds in has warning severity, so it only compares two empty sets. Add a failed error-severity row from a real producer, such as a failed `token_configured` or `authenticated_user` result from `verify_github` in `verification.py`, to the input passed to `format_github_section`. Then assert that this row renders as `[ERR]` and that the failed warning-severity rows render as `[WARN]`, not `[ERR]`. The test must fail if `format_github_section` returns no rows or marks every row `[WARN]`.

**Changes**:

applied
applied

## Round 2 — 2026-12-15

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
