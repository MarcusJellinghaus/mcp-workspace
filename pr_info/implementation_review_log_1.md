# review-implementation review log 1

## Round 1 — 2026-12-21

**Findings**:

`src/mcp_workspace/toolset/read.py:102` — medium — The tool description says every truncated result has `total_files`, `matched_files`, `folders` ("match counts per folder") and `hints`. That is wrong in two modes: with `output="files"` there is no `matched_files` and `folders` counts files, and a glob-only search adds only `folders` with no hints. The issue requires the tool descriptions to document the summary, so callers are told about keys that aren't there.
`src/mcp_workspace/toolset/reference.py:521` — medium — `search_reference_files` has the same wrong description of the truncated result for `output="files"` and glob-only searches.
`src/mcp_workspace/file_tools/search.py:463` — low — The `search_paths` docstring still says `max_result_lines` is "Maximum total lines in result output". The issue calls that wording wrong because the parameter is a character budget (`max_result_lines × 120`). Only the tool-level descriptions were fixed.
`src/mcp_workspace/file_tools/search.py:562` — low — The `search_files` util docstring has the same wrong "Maximum total lines in result output" description of `max_result_lines`.
`src/mcp_workspace/file_tools/search_limits.py:190` — low — The `max_result_lines=` hint always suggests at least double the current value, even when the 30,000-character limit leaves almost no room. At the default 200 it suggests 400, but anything above about 240 returns no more text.

**Decisions**:

tasks

- Fix the truncated-result description in the `read.py` tool description (src/mcp_workspace/toolset/read.py:102) so it matches each mode. Content search returns `total_files`, `matched_files`, `folders` (match counts per folder) and `hints`. `output="files"` returns no `matched_files`, and its `folders` counts files. A glob-only search adds only `folders`, with no `hints`. Check every key against what `search.py`/`search_limits.py` actually return.
- Make the same mode-specific correction to the truncated-result description of `search_reference_files` in src/mcp_workspace/toolset/reference.py:521.
- Correct the `max_result_lines` description in the `search_paths` docstring (src/mcp_workspace/file_tools/search.py:463). It now says 'Maximum total lines in result output'. It should describe a character budget (`max_result_lines × 120`, capped at 30,000 characters), using the same wording as the tool-level descriptions.
- Make the same correction to the `max_result_lines` description in the `search_files` util docstring (src/mcp_workspace/file_tools/search.py:562).
- In src/mcp_workspace/file_tools/search_limits.py:190, cap the suggested `max_result_lines=` value at the point where the 30,000-character limit takes over (30,000 / 120 = 250). Leave out the `max_result_lines=` hint if the current value is already at or above that cap. Add unit tests for both cases: the default 200 suggests no more than 250, and a value at or above 250 gives no `max_result_lines` hint.

**Changes**:

applied
applied
applied
applied
applied
applied

## Round 2 — 2026-12-21

**Findings**:

NO FINDINGS

**Decisions**:

dismiss

**Changes**:

dismiss
