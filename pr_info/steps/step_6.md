# Step 6 — Target module: strict issue → branch resolution

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_6.md`. Create `checks/branch_status_target.py` with the target type, the pure `select_branch` rule and the resolver. Tests first, then code, all checks (including tach and lint-imports), one commit.

## WHERE

- New: `src/mcp_workspace/checks/branch_status_target.py`
- New test: `tests/checks/test_branch_status_target.py`

## WHAT

```python
class TargetResolutionError(Exception):
    """The issue's branch cannot be resolved; the message lists the candidates."""

@dataclass(frozen=True)
class BranchStatusTarget:
    branch: str
    issue_number: int
    repo_url: str | None          # None: workspace repository (managers from project_dir)
    remote: bool
    label: str                    # "owner/repo#N"
    closing_pr: ClosingPRRef | None = None   # set when resolved via a closing PR

    def manager_kwargs(self, project_dir: Path) -> dict[str, Any]:
        """{"repo_url": …} for a reference project, else {"project_dir": …}."""

    def linked_branch_fields(
        self,
    ) -> tuple[LinkedBranchStatus, tuple[str, ...], int | None, ClosingPRRef | None]:
        """closing_pr set → (LINKED_VIA_PR, (), N, closing_pr); else (OK, (branch,), N, None)."""

def select_branch(
    issue_number: int, candidates: IssueBranchCandidates
) -> tuple[str, ClosingPRRef | None]: ...

def resolve_branch_status_target(
    project_dir: Path,
    issue_number: int,
    *,
    current_branch: str | None,
    repo_url: str | None = None,
) -> BranchStatusTarget: ...
```

## HOW

- Imports: `IssueBranchManager`, `ClosingPRRef` (`github_operations.issues`), `IssueBranchCandidates` (`…issues.issue_branch_candidates`), `GitHubRateLimitError`, `to_rate_limit_error` (`github_operations.caching.errors`), `LinkedBranchStatus` (`checks.branch_status_rendering`). No `git_operations`, no `toolset`.
- Resolver: build `IssueBranchManager(**kwargs)` and query inside one `try`; rate limits re-raised as `GitHubRateLimitError`; any other exception → `TargetResolutionError(f"could not resolve issue #{n}: {exc}") from exc`. `select_branch` errors pass through.
- `remote = repo_url is not None or branch != current_branch`.
- `label = f"{manager.repo_identifier.full_name}#{n}"`.

## ALGORITHM (`select_branch`)

```
ignored = [f"{u} (unreadable)" for u in c.unreadable]
linked = names of c.linked with name and repository_id == c.repository_id; others → ignored:
         name None → "branch deleted"; repository_id None (ref readable, repository null/unreadable) → "unreadable";
         repository_id != c.repository_id → "other repository"
if len(linked) == 1: return linked[0], None ; if > 1: raise TRE("Issue #N has several linked branches: 'a', 'b'")
prs = c.closing_prs with state == "OPEN", head_repository_id == c.repository_id, head_exists; others → ignored
      reasons: state.lower() ("merged"/"closed"), "deleted fork" (repo id None), "other repository", "branch deleted"
if len(prs) == 1: return prs[0].head_ref_name, ClosingPRRef(prs[0].number, prs[0].head_ref_name) ; if > 1: raise TRE("Issue #N has several open PRs that close it: #1 'a', #2 'b'")
raise TRE("Issue #N has no linked branch and no open PR that closes it" + ("; ignored: " + "; ".join(ignored) if ignored else ""))
```

Ignored entries name the candidate: `linked branch 'x'`, `PR #12 'x'`, or the parser's unreadable label.

## DATA

`BranchStatusTarget` (frozen dataclass); `TargetResolutionError(str)`.

## Tests (write first)

`tests/checks/test_branch_status_target.py` — `select_branch` without mocks:
- one linked branch → `(name, None)`; linked branch wins over closing PRs.
- two linked branches → error listing both.
- linked branch in another repo + one open in-repo PR → PR branch and `ClosingPRRef`.
- fork PR whose head is `main` (other repository id) → ignored; only ignored → error listing `PR #3 'main' (other repository)`.
- deleted fork, merged PR, deleted branch (`ref` null / `head_exists=False`), unreadable → each listed with its reason.
- linked branch with a name but `repository_id=None` → ignored as `linked branch 'x' (unreadable)`, not `other repository`.
- readable linked branch still resolves when a closing-PR node is unreadable.
- two open in-repo PRs → error listing both.
- nothing → `Issue #N has no linked branch and no open PR that closes it`.

Resolver (patch `mcp_workspace.checks.branch_status_target.IssueBranchManager`):
- `remote=False` when branch == current branch and `repo_url=None`; `remote=True` for another branch, for `current_branch=None`, and whenever `repo_url` is set.
- label from `repo_identifier.full_name`; `manager_kwargs` and `linked_branch_fields` outputs.
- `BranchLookupError` → `TargetResolutionError` starting `could not resolve issue #N`; `GitHubRateLimitError` propagates; a rate-limit `GithubException` (403 with rate-limit headers, as in existing caching tests) → `GitHubRateLimitError`.

## Commit

`feat(checks): resolve an issue's branch for check_branch_status`
