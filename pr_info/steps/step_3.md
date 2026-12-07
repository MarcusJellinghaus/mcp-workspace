# Step 3 — `open_ref_snapshot(..., ref=)` resolution

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement **step 3 only** from
> `pr_info/steps/step_3.md`. TDD: write the tests first, then the code. Run pylint,
> pytest (`-n auto`) and mypy through the MCP tools; all must pass. One commit.

## WHERE

- `src/mcp_workspace/git_operations/ref_snapshot.py`
- New: `tests/git_operations/test_ref_snapshot_ref.py` (`@pytest.mark.git_integration`)

## WHAT

```python
class RefNotFoundError(ValueError):
    """A caller-supplied ref does not resolve to a commit in the reference clone."""

def _resolve_ref(repo: Repo, ref: str) -> tuple[str, str] | None:
    """Return (label, full sha) for ref, or None when it does not resolve."""

@contextmanager
def open_ref_snapshot(
    path: Path, name: str, ref: str | None = None
) -> Iterator[RefSnapshot | RefFallback]: ...
```

## HOW

- `ref is None`: behaviour unchanged.
- `ref` given:
  - `is_option_like(ref)` (from `.core`) → `ValueError` before opening the repo;
  - not a repo → yield `RefFallback.NOT_A_REPO` (the caller turns that into a
    whole-call error);
  - otherwise resolve with `_resolve_ref`, without needing `origin` or a default
    branch, so a `NO_DEFAULT` repo still resolves `ref`;
  - unresolved → `RefNotFoundError(f"Ref '{ref}' is not in the clone of reference '{name}'")`.
- Resolve with `run_git_raw(repo, "rev_parse", "--verify", "-q", "--end-of-options", spec)`:
  rc 0 and non-empty output means resolved. Never raise on rc != 0.
- Label: `origin/<branch>` when the remote-tracking candidate resolved; otherwise
  `ref` as given.
- Update the docstrings of `open_ref_snapshot` and the module (it reads "at its
  `origin` default branch") to mention `ref`.

## ALGORITHM

```
stripped = ref.removeprefix("origin/")
rc, out = rev-parse --verify -q --end-of-options f"refs/remotes/origin/{stripped}^{{commit}}"
if rc == 0 and out: return f"origin/{stripped}", out
rc, out = rev-parse --verify -q --end-of-options f"{ref}^{{commit}}"   # original string
if rc == 0 and out: return ref, out
return None
```

## DATA

The yielded `RefSnapshot.ref` is the label; `.sha` is the full commit SHA.

## Tests

The reference has an `origin` remote (a bare repo in `tmp_path`), branches and tags.
- `None` → the default ref, as before.
- `origin/feature` and bare `feature` → the remote-tracking SHA, even when a local
  branch `feature` points elsewhere.
- Lightweight tag `v1` and annotated tag `v2` → the commit SHA (peeled).
- Full and short SHA → resolved.
- `origin/v1` with tag `v1` and no remote branch `v1` → `RefNotFoundError`. The stripped
  name is not used for the second lookup.
- A tree or blob SHA → `RefNotFoundError`.
- `-x` / `--all` → `ValueError`.
- A repo without `origin` → `ref` still resolves (tag).
- A plain folder with `ref` → yields `RefFallback.NOT_A_REPO`.
