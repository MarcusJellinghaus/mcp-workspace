# Step 1 — Public `check_linked_branch` and `LinkedBranchCheck`

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md` exactly. Write the tests first (`tests/checks/test_linked_branch.py`), then the module `src/mcp_workspace/checks/linked_branch.py`, then the release-notes entry. Do not touch `checks/branch_status.py` or any existing test (that is step 2 / out of scope). Run `run_format_code`, pylint, mypy, pytest (`-n auto`), tach, lint-imports and vulture; all must pass. Produce exactly one commit.

## Precondition

If `src/mcp_workspace/checks/linked_branch.py` already exists, write one line to `pr_info/.blocked.txt` and stop.

## WHERE

- Create `src/mcp_workspace/checks/linked_branch.py`
- Create `tests/checks/test_linked_branch.py`
- Modify `docs/release-notes.md`

## WHAT

```python
@dataclass(frozen=True)
class LinkedBranchCheck:
    state: LinkedBranchStatus
    linked_branches: tuple[str, ...]
    closing_prs: tuple[ClosingPRRef, ...]
    matching_closing_pr: ClosingPRRef | None
    closing_pr_candidate: ClosingPRRef | None

_UNKNOWN = LinkedBranchCheck(LinkedBranchStatus.UNKNOWN, (), (), None, None)

def check_linked_branch(
    manager: IssueBranchManager, issue_number: int, branch_name: str
) -> LinkedBranchCheck: ...
```

Module docstring: public linked-branch check for an explicit issue number; name-only data (closing PRs may include merged/fork PRs), same semantics as `check_branch_status` without `issue`.

Function docstring carries the state rules (moved here from `_collect_linked_branch_status` in step 2): a linked branch always wins over a closing PR; `closing_pr_candidate` is set only for `LINKED_VIA_PR` and for a `MISMATCH` sourced from exactly one non-matching closing PR; `matching_closing_pr` is the first closing PR headed by `branch_name`, independent of the state; never raises, never returns `NOT_CHECKED`.

## HOW

- Imports: `logging`, `dataclass`; `LinkedBranchStatus` from `mcp_workspace.checks.branch_status_rendering` (**not** from `branch_status` — cycle); `ClosingPRRef`, `IssueBranchManager` from `mcp_workspace.github_operations.issues`.
- `logger = logging.getLogger(__name__)`.
- Call the lookup **positionally, exactly once**: `manager.get_linked_branch_and_closing_prs_or_none(issue_number)` (existing wrapper tests assert `assert_called_once_with(255)`).
- No special case for `issue_number <= 0`: the lookup returns `None` for it.
- `checks/__init__.py` unchanged.

## ALGORITHM

```
try: result = manager.get_linked_branch_and_closing_prs_or_none(issue_number)
except Exception: logger.debug("Linked branch lookup failed", exc_info=True); result = None   # pylint: disable=broad-exception-caught
if result is None: return _UNKNOWN
branches, prs = result; matching = next((pr for pr in prs if pr.head_ref_name == branch_name), None)
state, candidate = AMBIGUOUS,None if len(branches)>1 | OK/MISMATCH,None if branches
                   | LINKED_VIA_PR,matching if matching | NOT_LINKED,None if not prs | MISMATCH,(prs[0] if len(prs)==1 else None)
return LinkedBranchCheck(state, tuple(branches), tuple(prs), matching, candidate)
```

## DATA

Returns `LinkedBranchCheck`. On `UNKNOWN`: `linked_branches == ()`, `closing_prs == ()`, both PR fields `None`.

## Tests — `tests/checks/test_linked_branch.py`

Manager is a `MagicMock`; branch `"255-feature"`, issue `255`. Helper reads **every field by attribute** (vulture needs `closing_prs` / `matching_closing_pr` read somewhere):

```python
def _fields(r: LinkedBranchCheck) -> tuple[...]:
    return (r.state, r.linked_branches, r.closing_prs, r.matching_closing_pr, r.closing_pr_candidate)
```

1. `test_state_matrix` — parametrized over `(lookup_result, expected_fields)`; asserts `_fields(result) == expected` and `lookup.assert_called_once_with(255)`. With `F = ClosingPRRef(10, "255-feature")`, `O = ClosingPRRef(10, "255-other")`, `O2 = ClosingPRRef(11, "255-other2")`:

   | Lookup result | state | linked | closing_prs | matching | candidate |
   |---|---|---|---|---|---|
   | `(["255-feature"], [])` | OK | `("255-feature",)` | `()` | None | None |
   | `(["255-old"], [])` | MISMATCH | `("255-old",)` | `()` | None | None |
   | `(["255-old"], [F])` | MISMATCH | `("255-old",)` | `(F,)` | F | None |
   | `(["255-a", "255-feature"], [])` | AMBIGUOUS | both | `()` | None | None |
   | `(["255-a", "255-b"], [F])` | AMBIGUOUS | both | `(F,)` | F | None |
   | `(["255-a", "255-b"], [O])` | AMBIGUOUS | both | `(O,)` | None | None |
   | `([], [])` | NOT_LINKED | `()` | `()` | None | None |
   | `([], [F])` | LINKED_VIA_PR | `()` | `(F,)` | F | F |
   | `([], [F, ClosingPRRef(11, "255-feature")])` | LINKED_VIA_PR | `()` | both | F (first) | F |
   | `([], [O])` | MISMATCH | `()` | `(O,)` | None | O |
   | `([], [O, O2])` | MISMATCH | `()` | `(O, O2)` | None | None |
   | `None` | UNKNOWN | `()` | `()` | None | None |

2. `test_lookup_exception_is_unknown` — lookup `side_effect = RuntimeError("boom")`; no exception escapes; `_fields(result) == (UNKNOWN, (), (), None, None)`.

## Release notes — `docs/release-notes.md`

New section at the top (above `#456`), same style as existing entries:

```markdown
## Next minor release — public linked-branch check (#457)

- New `check_linked_branch(manager, issue_number, branch_name) -> LinkedBranchCheck` in `mcp_workspace.checks.linked_branch`: the linked-branch check of `check_branch_status` (no `issue` argument) for an explicit issue number and a caller-built `IssueBranchManager`. Never raises; a failed lookup → `UNKNOWN`. Never returns `NOT_CHECKED`.
- `LinkedBranchCheck` (frozen): `state` (`LinkedBranchStatus`, unchanged semantics), `linked_branches`, `closing_prs` (all open closing PRs), `matching_closing_pr` (first closing PR headed by `branch_name`), `closing_pr_candidate`.
- Name-only data, as `check_branch_status` without `issue`: closing PRs are matched by head branch name and may include merged and fork PRs. `check_branch_status(issue=N)` uses a repository-aware lookup and can differ.
- `check_branch_status` output unchanged.
```

## Commit message

`feat(checks): public linked-branch check with explicit issue number (#457)`
