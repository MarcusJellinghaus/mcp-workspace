# Step 1: matching (no writing)

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_1.md`. Implement step 1 only,
> test first. Produce one commit with all checks passing.

## WHERE

- `src/mcp_workspace/file_tools/replace.py` (new)
- `tests/file_tools/test_replace.py` (new)

## WHAT

```python
def compile_replacement(pattern: str, replacement: str) -> re.Pattern[str]
def list_targets(project_dir: Path, glob: str) -> Targets
def plan_replacements(
    project_dir: Path, files: list[str], regex: re.Pattern[str], replacement: str
) -> Plan
```

## DATA (frozen dataclasses)

- `Targets(files: list[str], notes: list[str])`: notes are the access-rules warning and the
  brace glob note, when they apply.
- `Sample(line: int, old: str, new: str)`
- `FileChange(path: str, count: int, old: bytes, new: bytes, mode: int, refusal: str | None,
  sample: Sample | None)`; `old == new` means unchanged.
- `Plan(changes: list[FileChange], skipped: list[tuple[str, str]])`: `changes` holds every
  file with matches, `skipped` holds `(path, reason)`.

## HOW

- `list_accessible_files(".", project_dir)`, `_match_glob` and `_glob_note` from `search`,
  `access_rules_warning`, `normalize_path`, `require_access(..., FileAccess.READ_WRITE)`,
  `target_newline`.
- `compile_replacement`: `re.error` on the pattern raises `ValueError` (no literal
  fallback). Check the replacement with `regex.sub(replacement, "")`, turning `re.error`
  and `IndexError` into `ValueError`, so it fails before any file is read.

## ALGORITHM (per file)

```
link -> skip; normalize_path fails or not a regular file -> skip
raw = read bytes; OSError -> skip; decode utf-8 fails -> skip
parts = re.split(r"(\r\n|\r|\n)", text); ignore an empty last part
subn each line part with a callback: empty match -> ValueError (whole call); m.expand(replacement);
    line breaks in the result -> target_newline(raw, rel, project_dir)
no matches -> drop; else new = "".join(parts).encode (UnicodeEncodeError -> ValueError),
    refusal = require_access message, or "no write permission" if not os.access(W_OK)
```

`sample` is the first changed line. Cut both sides to about 200 characters, starting a
little before the first match, with `…` where cut.

## TESTS

`tests/file_tools/test_replace.py`, parametrized where possible:

- groups by number and name; inline `(?i)`; counts places, not lines
- invalid regex; unknown group by number and name, also when no file matches
- empty match refused (`.*`, `x*`, `\b`, `^\s*$` on an empty line); a trailing newline
  causes no phantom line
- CRLF, CR, mixed, no final newline, BOM: exact bytes kept outside the replaced text;
  `\x0c` and `\u2028` do not split a line
- `foo\s` does not match at a line end
- line break in the replacement takes the file's main ending
- replacement equal to the original: counted, `old == new`
- glob limits the files; brace note; a glob that matches nothing by construction raises
- hidden gitignored file absent; exposed read-write file included
- read-only rule, invalid rules file and `os.access` false (monkeypatched) set `refusal`
- non-UTF-8 file, unreadable file and symlink (`requires_symlinks`) are skipped
- surrogate in the replacement raises `ValueError`

Slow or integration tests: none.
