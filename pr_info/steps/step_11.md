# Step 11 — Phase 2, real run: write, chmod, stage, confirm

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 11 only** from
> `pr_info/steps/step_11.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`) and mypy through the MCP tools; all must pass. One commit.

## WHERE

- `src/mcp_workspace/toolset/_reference_copy_run.py` (`apply_items` gains the real run)
- `tests/toolset/test_reference_copy_run.py` (add tests; drop step 10's
  `NotImplementedError` test)

## WHAT

No new public names. `apply_items(..., dry_run=False)` now runs: per item, after
`_evaluate` and `decide()` (step 10), it acts on `Decision.action`, then confirms
staging once for the batch.

## HOW

- Real run, per item, in `order`:
  - `"write"` → `write_bytes_atomically(abs, R, executable=src_mode == "100755")`;
  - `"mode"` → `set_executable(abs, src_mode == "100755")` where `supports_exec_bit()`;
  - then, if `stage_needed`, `repo.stage_mode(git_rel, src_mode == "100755")`. Put its
    stderr into `warnings`, plus "git add --chmod stages content as well as mode;
    replaced any partial staging of this path";
  - an `OSError` → outcome `failed` with the error in `reason`; the other items
    continue.
- `.gitattributes` items are written first; the filter drivers of the remaining items
  are read after that (step 10's second batch), so they are rendered with the new
  attributes.
- Windows, `core.fileMode=true` (`mode_settable` False): a tracked mode-only difference
  is already `refused` by `decide()` (step 9). For a `"write"`, add the warning "mode
  100755 not applied: this platform can't set the executable bit" only when the mode
  would change: tracked and `index_mode != src_mode`, or untracked/missing and
  `src_mode == "100755"`. No warning for `identical`, `refused` or a write whose mode
  already matches.
- After the loop, if anything was staged: `index2 = repo.read_index()`. For each item
  that called `stage_mode`:
  - `entry = index2.get(fold_path(git_rel))`;
  - `staged = entry is not None and entry.mode == src_mode`;
  - `entry is None` (git add refused the path, e.g. an untracked ignored file) →
    `staged = False`, plus the warning "not staged: git add did not add this path
    (gitignored?)"; never retry with `-f`;
  - entry present with another mode (e.g. git add rc 0 but no index change) →
    `staged = False`, plus the warning "not staged: the index shows mode
    {entry.mode}, not {src_mode}".
- Items that didn't call `stage_mode` keep `staged = None`.
- Outcome after the index check: an item whose action was `"mode"`, where
  `set_executable` changed nothing (returned False, or was skipped because
  `supports_exec_bit()` is False) and `staged` is False, is changed from `mode_set`
  to `identical`. Its `staged` stays False, and the staging warnings are kept. That
  follows the issue: `mode_set` only if the mode was changed or staged.

## ALGORITHM

```
for i in order:
    ev = _evaluate(i); if ev.decision.action == "none" or dry_run: item[i] = to_dict(ev); continue
    try: write / set_executable; if stage_needed: ok, err = repo.stage_mode(...)
    except OSError as exc: failed
    if i is the last .gitattributes item: read filter drivers for the rest
if staged_any: index2 = read_index(); confirm per item (None entry → False + warning)
```

## DATA

`staged` is `True`, `False` or `None` (no staging attempted). Item dicts as in step 10,
without `diff`.

## Tests

- A `100755` source into an untracked destination with `core.fileMode=false` →
  `created`, `staged` True, the index mode is `100755`, and `git hash-object --path`
  equals the blob.
- An LF `.bat` blob with `*.bat text eol=crlf` → the file is written with CRLF. A
  following dry run → `identical` with no line-ending note.
- A `.gitattributes` item in the same batch is written first, and later items are
  rendered with the new attributes.
- An exposed, gitignored, untracked `100755` destination under `core.fileMode=false`
  (`.gitignore` matches it; the hand-built plan marks it writable, as an
  `.mcp-file-access` exposure would) → the file is written (`created`), `staged`
  False, `warnings` hold git's stderr and the "not staged" warning, no index entry for
  the path, and the other items in the call complete.
- The same exposed, gitignored, untracked path, already holding identical content,
  with a `100755` source and `supports_exec_bit` mocked False (so nothing is
  chmodded) → `git add` refuses it, and the outcome is `identical` (not `mode_set`),
  `staged` False, with the "not staged" warning.
- A tracked destination with different content and `overwrite=True` →
  `overwritten`; differing only in mode → `mode_set`, index mode updated under
  `core.fileMode=false`.
- POSIX only: `core.fileMode=true`, a `100755` source → the file on disk is `0o755`
  with umask 022; nothing staged (`staged` None).
- Windows `core.fileMode=true` (mock `supports_exec_bit` False and the repo's
  `file_mode` True, so it runs on any OS): a missing destination with a `100755`
  source → `created` plus the "not applied" warning; a `100644` source → no warning.
- A write error (mock `write_bytes_atomically` to raise `OSError`) → `failed`, and other
  items complete.
- Non-git workspace → raw bytes written, top-level note, `staged` None.
