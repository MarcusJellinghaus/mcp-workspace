# Step 9 — Pure decision: `destination_mode`, `decide`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 9 only** from
> `pr_info/steps/step_9.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`) and mypy through the MCP tools; all must pass. One commit.

## WHERE

- New: `src/mcp_workspace/toolset/_reference_copy_run.py` (decision part only; steps
  10 and 11 add `apply_items`)
- New: `tests/toolset/test_reference_copy_decide.py` (unit tests, table-driven with
  `pytest.mark.parametrize`)

## WHAT

```python
def destination_mode(
    *, posix: bool, git: bool, file_mode: bool, index_mode: str | None, disk_mode: str | None
) -> str | None:
    """The destination's mode per the issue's "Destination mode" rules; None = unknown."""

@dataclass(frozen=True)
class DestState:
    exists: bool
    tracked: bool              # stage-0 index entry
    conflicted: bool           # any stage > 0
    writable: bool             # False: .mcp-file-access makes it read-only
    content_same: bool
    current_mode: str | None   # from destination_mode(); None = unknown
    source_mode: str | None    # None for folder reads
    chmod_needed: bool         # POSIX disk mode differs from source mode
    stage_needed: bool         # see HOW
    mode_settable: bool        # False only for a git workspace on Windows with core.fileMode=true

@dataclass(frozen=True)
class Decision:
    action: Literal["none", "write", "mode"]   # what a real run does
    outcome: str
    reason: str | None

def decide(state: DestState, *, overwrite: bool, dry_run: bool) -> Decision: ...
```

## HOW

- `destination_mode` rules:
  - non-git workspace → `disk_mode` on POSIX, else None;
  - `file_mode=True` → `disk_mode` on POSIX, else `index_mode`;
  - `file_mode=False` → `index_mode` if tracked (`index_mode` not None); otherwise
    `disk_mode` on POSIX, else None.
  - Never `os.stat` on Windows: the caller passes `disk_mode=None` there.
- The caller (step 10) computes `stage_needed` and `mode_settable`. `stage_needed` is: git workspace and not `file_mode`
  and `source_mode` set and (tracked and `index_mode != source_mode`, or untracked and
  `source_mode == "100755"`).
- "mode differs" = `current_mode` known, `source_mode` known, and different. Unknown
  counts as a match.
- A tracked destination's mode is `current_mode` and nothing else (the Destination mode
  rule). Under `core.fileMode=false` that is the index mode, so an index mode equal to
  the source is a match, whatever the POSIX disk mode: same content → `identical`.
  `chmod_needed` / `stage_needed` drive `mode_set` only for untracked destinations.
- Tracked, mode differs, `mode_settable` False (Windows, `core.fileMode=true`: no chmod,
  nothing to stage) → `refused` with reason `"mode {cur} → {src} not applied: this
  platform can't set the executable bit"`, in a real run and a dry run alike, with or
  without `overwrite`. Never `mode_set`.
- Outcome names: real `created|overwritten|mode_set|identical|refused`; dry
  `would_create|would_overwrite|would_set_mode|identical|refused`. `failed` comes only
  from steps 10 and 11 (I/O and git errors).

## ALGORITHM

```
if conflicted: return refused "has conflict stages in the index; resolve the conflict first"
if not exists: d = ("write", created/would_create)
elif not content_same: d = needs_overwrite("write", overwritten/would_overwrite, "exists and differs")
elif tracked and mode_differs and not mode_settable: return refused f"mode {cur} → {src} not applied: this platform can't set the executable bit"
elif tracked and mode_differs: d = needs_overwrite("mode", mode_set/would_set_mode, f"exists and differs (mode {cur} → {src})")
elif not tracked and (chmod_needed or stage_needed): d = ("mode", mode_set/would_set_mode, "would stage mode 100755" if dry and stage_needed)
else: return identical
needs_overwrite: real & !overwrite → refused f"{msg}; pass overwrite=True"; dry & !overwrite → reason "a real copy needs overwrite=True"
read-only (not writable) and action != none: real → refused "read-only"; dry → keep outcome, reason "read-only — a real copy would be refused"
```

## DATA

`Decision(action, outcome, reason)`. `reason` is None for a plain success.

## Tests

One parametrised row per bullet of the issue's **Outcomes and `overwrite`** and
**Destination mode**:
- missing → created / would_create;
- differs → refused without overwrite (reason contains `pass overwrite=True`),
  overwritten with it, would_overwrite in dry run (reason `a real copy needs
  overwrite=True`);
- tracked, same content, mode differs → refused (`mode 100644 → 100755`), mode_set with
  overwrite, would_set_mode in dry run;
- untracked, same content, `stage_needed` → mode_set without overwrite; dry run →
  would_set_mode with `would stage mode 100755`;
- same content and mode → identical (also read-only → identical);
- conflicted → refused;
- read-only and differs → real refused `read-only`; dry would_overwrite with
  `read-only — a real copy would be refused`;
- unknown current mode with a `100755` source, tracked → identical (unknown = match);
- tracked, `core.fileMode=false`, same content, index mode equals the source mode but
  the POSIX disk mode differs (`chmod_needed` True) → identical, not mode_set;
- tracked, same content, mode differs, `mode_settable` False → refused with
  `not applied`, with and without overwrite, real and dry run;
- `destination_mode` matrix: POSIX/Windows × git/non-git × file_mode × tracked/untracked.
