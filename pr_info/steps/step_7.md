# Step 7 — Diff report

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 7 only** from
> `pr_info/steps/step_7.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`) and mypy through the MCP tools; all must pass. One commit.

## WHERE

- `src/mcp_workspace/file_tools/edit_file.py`: rename `_create_diff` → `create_diff`
  (update its two callers).
- `src/mcp_workspace/git_operations/conflicts.py`: rename `_is_binary` → `is_binary`
  (update its two callers).
- New: `src/mcp_workspace/toolset/_reference_copy_diff.py`
- New: `tests/toolset/test_reference_copy_diff.py` (unit tests, no git process)

## WHAT

```python
def line_ending_label(data: bytes) -> str:
    """"CRLF", "LF", "CR", "mixed" or "none", from count_line_endings(data)."""

def describe_difference(rendered: bytes, current: bytes, dest: str) -> tuple[str | None, list[str]]:
    """Return (diff, notes) for a dry_run item whose content differs.

    diff: unified diff of current → rendered with line endings normalised, or
    "binary, differs" when either side is binary, or None when only line endings differ.
    notes: "line endings: destination LF, checkout writes CRLF" when they differ.
    """

def cap_diffs(items: list[dict[str, Any]], max_lines: int | None) -> None:
    """Cap the combined "diff" text across items in order (in place)."""
```

## HOW

- `from mcp_workspace.file_tools.edit_file import create_diff`. This is safe at module
  level: `file_tools` doesn't import git.
- `is_binary`: import it inside `describe_difference`
  (`from mcp_workspace.git_operations.conflicts import is_binary`). `conflicts.py`
  imports GitPython at module level, and building the tools must not.
- Decode both sides with `errors="replace"`. Normalise them with
  `mcp_coder_utils.fs.normalize_line_endings` before `create_diff(current, rendered, dest)`.
- Counting uses `mcp_coder_utils.fs.count_line_endings` (bytes).
- The mode difference is not part of this module. The caller puts it in `reason`.

## ALGORITHM

```
describe_difference:
  notes = [] ; a, b = line_ending_label(current), line_ending_label(rendered)
  if a != b and "none" not in (a, b): notes.append(f"line endings: destination {a}, checkout writes {b}")
  if is_binary(current) or is_binary(rendered): return "binary, differs", notes
  diff = create_diff(norm(current), norm(rendered), dest); return (diff or None), notes
cap_diffs: budget = max_lines; for item with item["diff"]: cut at budget,
  append "[diff truncated]\n" at the cut, later items: diff=None + warning "diff truncated"
```

## DATA

`cap_diffs` mutates `item["diff"]` (`str | None`) and `item["warnings"]` (`list[str]`).
`max_lines` of `None` or `0` means no cap.

## Tests

- A text change → a unified diff with `a/<dest>`/`b/<dest>` headers.
- CRLF vs LF with the same text → diff None and a line-endings note.
- A NUL byte on either side → `"binary, differs"`.
- `cap_diffs`: budget 5 with diffs of 3 and 4 lines → the first is kept, the second is
  cut after 2 lines plus the marker, and a third item gets diff None and the
  `diff truncated` warning. `None` and `0` → unchanged.
- Existing `edit_file` and conflict tests still pass after the renames.
