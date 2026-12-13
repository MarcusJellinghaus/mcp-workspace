# Step 1 — `unstable` and `draft` are mergeable problem states

## LLM prompt

> Read `pr_info/steps/summary.md`, then implement `pr_info/steps/step_1.md`
> exactly. Write the test changes first, confirm the new cases fail, then
> change `_pr_fetch.py` and the docs. Keep the diff minimal; do not touch the
> fingerprint, `PROBLEM_MAX_AGE`, `MAX_AGE` or `PRS_CACHE_VERSION`. Run the
> project's required checks and finish with exactly one commit.

## Precondition

`_mergeable_problem` in `src/mcp_workspace/github_operations/caching/_pr_fetch.py`
currently reads `return state == "blocked"`. If it does not, write one line to
`pr_info/.blocked.txt` and stop.

## 1. Tests first — `tests/github_operations/caching/test_pull_requests_expiry.py`

WHERE / WHAT:

- `TestProblemPredicates.test_mergeable_problem`: change `("unstable", False)`
  to `("unstable", True)` and add `("draft", True)`. Other cases unchanged.
- `TestProblemExpiry.test_mergeable_blocked` → rename to
  `test_mergeable_problem` and parametrise:

  ```python
  @pytest.mark.parametrize("state", ["blocked", "unstable", "draft"])
  def test_mergeable_problem(self, state: str) -> None:
      env = _Env()
      env.mergeable = state
      _one_run(env, "mergeable_state", _open_pr(), _issue())
      _assert_short("mergeable_state")
  ```

- `TestRefetch.test_expired_blocked_refetched` → rename to
  `test_expired_problem_refetched`, same parametrisation, body unchanged except
  `env.mergeable = state`.
- `TestCleanExpiry.test_mergeable` (`clean` / `dirty` / `behind`) unchanged.

Until part 2 below is done, only the new `unstable` / `draft` cases of
`TestProblemPredicates.test_mergeable_problem` and
`TestProblemExpiry.test_mergeable_problem` fail. The
`test_expired_problem_refetched` cases already pass: `_expire_slot` forces
`expires_at` into the past for any state.

## 2. Implementation — `src/mcp_workspace/github_operations/caching/_pr_fetch.py`

WHAT: module-level constant directly above `_mergeable_problem`; signature
unchanged.

```python
# Merge states whose change may not move the mergeable_state fingerprint.
_MERGEABLE_PROBLEM_STATES = frozenset({"blocked", "unstable", "draft"})


def _mergeable_problem(state: str | None) -> bool:
    """Return True if the merge state is ``blocked``, ``unstable`` or ``draft``."""
    return state in _MERGEABLE_PROBLEM_STATES
```

HOW: no import changes; `pull_requests.py` already imports `_mergeable_problem`
and `_mergeable_state` already passes `problem=_mergeable_problem(state)` to
`_store`.

ALGORITHM: `state in _MERGEABLE_PROBLEM_STATES` (None → False).

DATA: `bool`; True → entry stored with `PROBLEM_MAX_AGE`, else `MAX_AGE`.

## 3. Docs — add `unstable`, `draft` next to `blocked`, minimal wording change

- `src/mcp_workspace/github_operations/caching/pull_requests.py` module
  docstring, last paragraph:
  `Problem results (open alerts, unresolved threads or changes requested,`
  `` ``blocked``, ``unstable`` or ``draft`` merge states) expire after ...``
- `src/mcp_workspace/github_operations/caching/_store.py` comment above
  `PROBLEM_MAX_AGE`:
  `` # Results whose change the fingerprint can't see: open alerts, unresolved threads, `blocked`, `unstable`, `draft`. ``
  (wrap to two comment lines if it exceeds the line length).
- `README.md` cache section: `` (open alerts, unresolved threads or changes
  requested, `blocked`, `unstable`, `draft`) ``.
- `docs/release-notes.md`: new section at the top, above #490:

  ```markdown
  ## Next minor release — mergeable_state unstable / draft expire early (#491)

  - `PullRequestCache.mergeable_state`: a cached `unstable` or `draft` merge state is re-read after 7.5–10 min (`PROBLEM_MAX_AGE`), like `blocked`, instead of after 6 h.
  - No cache version bump; entries stored before the change keep their old expiry until they expire or the fingerprint moves.
  ```

  Leave the #479 entry unchanged (historical).

## Commit

One commit with the test file, `_pr_fetch.py`, `pull_requests.py`,
`_store.py`, `README.md` and `docs/release-notes.md`. Message:

```
fix(cache): expire mergeable_state unstable and draft after PROBLEM_MAX_AGE (#491)
```
