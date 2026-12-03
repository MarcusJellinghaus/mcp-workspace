# Step 3 — Toolset: `github_issue_blocked_by_add` / `github_issue_blocked_by_remove`

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_2.md` (the `write_blocked_by` contract),
> then implement `pr_info/steps/step_3.md` with TDD: write
> `tests/github_operations/test_github_dependencies_tools.py` and the registration-list updates first,
> then the module. Run pylint, pytest (`-n auto`) and mypy; all must pass. Produce one commit.

## WHERE

- New: `src/mcp_workspace/toolset/github_dependencies.py`
- Modified:
  - `src/mcp_workspace/toolset/_github_common.py`: add `reference_name_text(effect)`, moved verbatim
    from `github_write.py`'s `_reference_name_text`.
  - `src/mcp_workspace/toolset/github_write.py`: delete `_reference_name_text`; import
    `reference_name_text` from `_github_common` and rename its uses.
  - `src/mcp_workspace/toolset/__init__.py`: import `github_dependencies`; add
    `github_dependencies.register` to `_GROUPS` right after `github_write.register`.
- Tests:
  - New `tests/github_operations/test_github_dependencies_tools.py`.
  - `tests/toolset/test_toolset.py::EXPECTED`: add
    `"github_issue_blocked_by_add": ("workspace.github", False)` and the same for `_remove`.
  - New `tests/toolset/tool_schemas/github_issue_blocked_by_add.json` and `..._remove.json` (below).
  - `tests/github_operations/test_github_write_tools_reference.py`: add
    `("github_issue_blocked_by_add", {"number": 42, "blocker": 43})` and the `_remove` case to
    `_TOOL_CASES`, plus ids `issue_blocked_by_add` / `issue_blocked_by_remove` to `_TOOL_IDS`.

## WHAT

```python
class ParsedBlocker(NamedTuple):
    hostname: str | None   # set only by the URL form
    full_name: str | None  # "owner/repo"; None for N / #N
    number: int

def parse_blocker(blocker: int | str) -> ParsedBlocker: ...           # raises ValueError
def _allowed_repos(ctx: WorkspaceContext, own: RepoIdentifier, reference_name: str | None
                   ) -> tuple[dict[tuple[str, str], str | None], list[str]]: ...
def _blocked_by_write(ctx: WorkspaceContext, number: int, blocker: int | str,
                      remove: bool, reference_name: str | None) -> str: ...
def register(sink: ToolSink, ctx: WorkspaceContext) -> None: ...     # two tools
```

Tool signatures (inside `register`, `@log_function_call`, `Annotated[..., Field(description=...)]`):

```python
def github_issue_blocked_by_add(
    number: int,                       # the blocked issue
    blocker: int | str,                # see accepted forms
    reference_name: str | None = None, # Field(description=reference_name_text("`number` refers to an issue in"))
) -> str
def github_issue_blocked_by_remove(...same...) -> str
```

Both return `_blocked_by_write(ctx, number, blocker, remove, reference_name)` and are registered with
`sink.add(tool_spec(fn, group="workspace.github", read_only=False))`.

Docstrings (both), short:
- what it does + "This writes to GitHub."
- To mark A as **blocking** B, call `github_issue_blocked_by_add(B, A)`.
- Accepted `blocker` forms: `N` / `#N` (same repo as `number`), `owner/repo#N`, an issue URL
  `https://<host>/owner/repo/issues/N` on the same host (trailing `/`, `#fragment`, `?query` tolerated).
  PR URLs and other hosts are rejected.
- Allowed blocker repos: the workspace repo and the reference projects.
- Add: an existing link is an error. Remove: a missing link is an error.
- Returns the reply format (see DATA).

## HOW

- Module imports at top: only stdlib, pydantic, `mcp_coder_utils`, `toolset._context`,
  `toolset._github_common`, `mcp_workspace.utils.repo_identifier` (no PyGithub/GitPython).
  Lazy inside functions: `GithubException`, `RetryError` from `mcp_workspace.github_operations`;
  `format_dependency_ref` from `mcp_workspace.github_operations.formatters`;
  `get_repository_identifier` from `mcp_workspace.git_operations.remotes` (GitPython).
  `test_toolset_imports.py` checks this.
- Every manager comes from `_github_common.issue_manager(ctx, name)`. The reference tests patch
  `mcp_workspace.github_operations.issues.IssueManager` and assert the last constructor kwargs.
- Errors: `except (GithubException, RetryError, ValueError) as exc: return api_error(exc, reference_name)`.
  `api_error` is unchanged.

## ALGORITHM — `_blocked_by_write`

```
if number <= 0: return f"Error: invalid issue number: {number}{suffix}"
parsed = parse_blocker(blocker)                 # ValueError → f"Error: {exc}{suffix}"
manager = issue_manager(ctx, reference_name)    # ValueError → f"Error: {exc}" (names the project)
blocker_mgr = manager                           # same-repo forms: no identity lookup, one manager
if parsed.full_name: own = manager.repo_identifier; host check; key = (host, full_name) lowercased
    if key != own key: allowed, notes = _allowed_repos(...); not in allowed → error; blocker_mgr = issue_manager(ctx, allowed[key])
if blocker_mgr is manager and parsed.number == number: return f"Error: an issue cannot block itself{suffix}"
link = manager.write_blocked_by(number, blocker_mgr, parsed.number, remove); None → repo_access_error(manager)
render reply with format_dependency_ref(link.blocker, link.repo_full_name)
```

Details:
- `parse_blocker`:
  - `bool` → reject. `int` → must be > 0.
  - `str`: strip, then match in order:
    - `^#?(\d+)$`
    - `^([\w.-]+)/([\w.-]+)#(\d+)$`
    - `^https://([^/?#]+)/([^/?#]+)/([^/?#]+)/issues/(\d+)/?(?:[?#].*)?$`
  - Number must be > 0. No match →
    `ValueError("invalid blocker '<value>': expected N, #N, owner/repo#N or an issue URL")`.
    A `/pull/N` URL falls through to this error.
- Host check (URL form only): `parsed.hostname.lower() != own.hostname.lower()` →
  `"Error: blocker URL host <h> differs from the issue's host <own.hostname>{suffix}"`.
  For `owner/repo#N`, the host is `own.hostname`.
- `_allowed_repos`, called only for a cross-repo key, so the workspace-remote lookup never runs for
  same-repo forms:
  - Workspace identity: `own` if `reference_name is None`; otherwise `get_repository_identifier(ctx.project_dir)`
    in `try/except Exception` (`None` → note `"workspace (no GitHub origin)"`).
  - Each `ctx.reference_projects` item: `RepoIdentifier.from_repo_url(p.url)` if `p.url`, in
    `try/except ValueError` (failure or no URL → note `"reference project '<name>' (no URL)"`).
  - Map key: `(ident.hostname.lower(), ident.full_name.lower())`; value: `None` (workspace) or the
    reference project name. This compares the hostname too, because issue ids are per GitHub instance.
- Disallowed → `"Error: blocker repo <host>/<owner/repo> is not allowed; allowed: <comma list of owner/repo>"`
  plus `"; can't match: <notes>"` when notes exist, then `{suffix}`.
- Reply:
  - add: `f"Marked #{number} as blocked by {ref} — {link.url}{count}"`
  - remove: `f"Removed blocker {ref} from #{number} — {link.url}{count}"`
  - `count = "" if link.open_blockers is None else f" (open blockers: {link.open_blockers}, may lag)"`

## DATA

- Tools return `str`: the reply line, or `"Error: ..."`.
- Schema files (stripped format, like `github_subissue_add.json`):

```json
{
  "properties": {
    "blocker": {"anyOf": [{"type": "integer"}, {"type": "string"}]},
    "number": {"type": "integer"},
    "reference_name": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": null}
  },
  "required": ["number", "blocker"],
  "type": "object"
}
```

If the snapshot test shows a different generated shape for `int | str`, copy the generated one.

## Tests (write first) — `test_github_dependencies_tools.py`

Patch `mcp_workspace.github_operations.issues.IssueManager` with a `side_effect` that returns a new
mock per construction (not one shared `return_value`), so `blocker_mgr is manager` is only true when
the toolset reuses the first manager. Each mock's `repo_identifier` is a real `RepoIdentifier` for the
repo it was built for (`RepoIdentifier("owner", "repo")` for the workspace), and the first manager's
`write_blocked_by` returns a real `BlockedByLink`. Use
the `make_tools` fixture with reference projects `sibling` (`https://github.com/owner/sibling`),
`ghe` (`https://ghe.corp.com/owner/ghe`) and `nourl` (url `None`).

- Parsing (parametrized unit tests of `parse_blocker`):
  - accepted: `5`, `"5"`, `"#5"`, `"owner/sibling#5"`, a URL, a URL with a trailing `/`, a URL with `#issuecomment-1`, a URL with `?x=1`;
  - rejected: `0`, `True`, `"abc"`, a `/pull/5` URL, `"owner/repo#"`.
- Same-repo forms → `write_blocked_by(number, <same manager>, 5, False)`, exactly one `IssueManager`
  construction, and `repo_identifier` never read before construction.
- `owner/sibling#5` → a second manager with `repo_url="https://github.com/owner/sibling"`.
- With `reference_name="sibling"`, a workspace blocker → the second manager gets `project_dir`. Patch
  `get_repository_identifier` to return `RepoIdentifier("owner", "repo")`.
- Disallowed repo `other/x#5` → error naming the allowed repos and `nourl`; no write.
- Hostname mismatch: a URL on `ghe.corp.com` (matches `ghe` by name only) → host error; no write.
- Hostname in the allowed-repos key: `blocker="owner/ghe#5"` on the github.com workspace (reference
  project `ghe` is on `ghe.corp.com`) → "not allowed" error; no write, no second `IssueManager`.
  A map keyed on `owner/repo` alone would wrongly accept it.
- Self-link: `number=5, blocker="#5"`, `"owner/repo#5"` and the URL form all → "cannot block itself"; no write.
- Not a self-link: `number=5, blocker="owner/sibling#5"` → `write_blocked_by(5, <second manager>, 5, False)`
  is called and the reply is not "cannot block itself". This proves the check compares repo and
  number, not the number alone.
- Replies: add/remove text, a cross-repo ref renders `owner/sibling#5`, and a count of `None` omits
  the parenthesis.
- `write_blocked_by` raising `ValueError("blocker owner/sibling#5 not found or not readable")` →
  returned as `Error: ...`.
- `write_blocked_by` returning `None` → `repo_access_error` text.
- A rate-limit exception → `api_error` rate-limit text.

## Checks

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`.
`check_file_size(max_lines=750)` for `github_write.py` / the new module. Then `run_format_code` and commit.
