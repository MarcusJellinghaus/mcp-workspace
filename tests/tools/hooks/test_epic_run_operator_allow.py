"""Unit tests for tools/hooks/epic_run_operator_allow.py.

The script is loaded by file path: ``tools/hooks/`` is not a package.
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

_HOOK_PY = (
    Path(__file__).resolve().parents[3]
    / "tools"
    / "hooks"
    / "epic_run_operator_allow.py"
)


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("epic_run_operator_allow", _HOOK_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hook = _load()

_BARE = "mcp-coder gh-tool merge-pr 12"
_MERGE_PR = f"{_BARE} > .scratch/merge_pr_12.log 2>&1"
_SECTION = f"{_BARE} --repo mcp_coder > .scratch/merge_pr_mcp_coder_12.log 2>&1"
_REPO = f"{_BARE} --repo o/r > .scratch/merge_pr_o_r_12.log 2>&1"


def _with_repo(value: str, log_name: str, tail: str = " 2>&1") -> str:
    return f"{_BARE} --repo {value} > .scratch/merge_pr_{log_name}_12.log{tail}"


def _bash(command: object) -> dict[str, object]:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


@pytest.mark.parametrize(
    "payload",
    [
        {"tool_name": "mcp__mcp-workspace__git_branch", "tool_input": {"name": "x"}},
        {"tool_name": "mcp__mcp-workspace__git_branch_delete", "tool_input": {}},
        {"tool_name": "mcp__mcp-workspace__github_issue_set_status"},
        _bash(_MERGE_PR),
        _bash(_SECTION),
        _bash(_REPO),
        _bash(_with_repo("_private", "_private")),
        _bash(
            "mcp-coder gh-tool merge-pr 479 --repo MarcusJellinghaus/mcp-workspace"
            " > .scratch/merge_pr_MarcusJellinghaus_mcp-workspace_479.log 2>&1"
        ),
        _bash(_with_repo("o/my.repo_x", "o_my.repo_x")),
    ],
)
def test_decide_allows(payload: dict[str, object]) -> None:
    assert hook.decide(payload) == hook.ALLOW


@pytest.mark.parametrize(
    "payload",
    [
        _bash(_BARE),
        _bash(f"{_BARE} > .scratch/merge_pr_13.log 2>&1"),
        _bash(f"{_BARE} > /tmp/merge_pr_12.log 2>&1"),
        _bash(f"{_BARE} > .scratch/../x.log 2>&1"),
        _bash(f"{_BARE} > .scratch/merge_pr_12.log"),
        _bash(f"{_BARE} >> .scratch/merge_pr_12.log 2>&1"),
        _bash(f"{_MERGE_PR}; rm -rf x"),
        _bash(f"{_MERGE_PR}\nrm -rf x"),
        _bash(f"{_MERGE_PR}\n"),
        _bash("gh pr merge 12"),
        _bash(f"{_BARE} --project-dir x > .scratch/merge_pr_12.log 2>&1"),
        _bash(f"{_MERGE_PR} --project-dir x"),
        _bash("mcp-coder gh-tool merge-pr ١٢ > .scratch/merge_pr_١٢.log 2>&1"),
        # --repo: only the space form, always with a value
        _bash(f"{_BARE} --repo=mcp_coder > .scratch/merge_pr_mcp_coder_12.log 2>&1"),
        _bash(f"{_BARE} --repo > .scratch/merge_pr_12.log 2>&1"),
        _bash(f"{_BARE} --repo  > .scratch/merge_pr__12.log 2>&1"),
        # --repo: section names
        _bash(_with_repo("a.b", "a.b")),
        _bash(_with_repo("-x", "-x")),
        _bash(_with_repo("..", "..")),
        _bash(_with_repo("a/b/c", "a_b_c")),
        _bash(_with_repo("a/b/c", "a_b/c")),
        _bash(_with_repo("../x", ".._x")),
        _bash(_with_repo("/x", "_x")),
        # --repo: owner/repo with a leading "." or "-"
        _bash(_with_repo(".o/r", ".o_r")),
        _bash(_with_repo("-o/r", "-o_r")),
        _bash(_with_repo("o/.r", "o_.r")),
        _bash(_with_repo("o/-r", "o_-r")),
        # --repo: log name does not match
        _bash(f"{_BARE} --repo mcp_coder > .scratch/merge_pr_mcp_coder_13.log 2>&1"),
        _bash(f"{_BARE} --repo mcp_coder > .scratch/merge_pr_12.log 2>&1"),
        _bash(_with_repo("mcp_coder", "other")),
        _bash(_with_repo("o/r", "o_x")),
        _bash(_with_repo("o/r", "x_r")),
        _bash(_with_repo("o/r", "o/r")),
        _bash(f"{_BARE} --repo o/r > .scratch/merge_pr_o_r_13.log 2>&1"),
        _bash(f"{_BARE} --repo mcp_coder > /tmp/merge_pr_mcp_coder_12.log 2>&1"),
        _bash(f"{_BARE} --repo o/r > /tmp/merge_pr_o_r_12.log 2>&1"),
        # --repo: extra arguments
        _bash(
            f"{_BARE} --project-dir x --repo mcp_coder"
            " > .scratch/merge_pr_mcp_coder_12.log 2>&1"
        ),
        _bash(
            f"{_BARE} --repo mcp_coder --project-dir x"
            " > .scratch/merge_pr_mcp_coder_12.log 2>&1"
        ),
        _bash(
            f"{_BARE} --repo mcp_coder --repo mcp_coder"
            " > .scratch/merge_pr_mcp_coder_12.log 2>&1"
        ),
        _bash(f"{_BARE} --repo o/r --repo o/r > .scratch/merge_pr_o_r_12.log 2>&1"),
        _bash(f"{_SECTION} --project-dir x"),
        # --repo: injection
        _bash(f"{_SECTION}; rm -rf x"),
        _bash(f"{_REPO}; rm -rf x"),
        _bash(f"{_SECTION} && x"),
        _bash(f"{_REPO} && x"),
        _bash(_with_repo("a;rm", "a;rm")),
        _bash(_with_repo("$(x)", "$(x)")),
        _bash(_with_repo("`x`", "`x`")),
        _bash(_with_repo("o/$(x)", "o_$(x)")),
        _bash(_with_repo("o/`x`", "o_`x`")),
        _bash(f"{_SECTION}\n"),
        _bash(f"{_REPO}\n"),
        _bash(f"{_SECTION}\nrm -rf x"),
        _bash(f"{_REPO}\nrm -rf x"),
        # --repo: non-ASCII letters or digits
        _bash(_with_repo("é", "é")),
        _bash(_with_repo("١٢", "١٢")),
        _bash(_with_repo("o/é", "o_é")),
        _bash(_with_repo("é/r", "é_r")),
        # --repo: redirect
        _bash(_with_repo("mcp_coder", "mcp_coder", tail="")),
        _bash(_with_repo("o/r", "o_r", tail="")),
        _bash(f"{_BARE} --repo mcp_coder >> .scratch/merge_pr_mcp_coder_12.log 2>&1"),
        _bash(f"{_BARE} --repo o/r >> .scratch/merge_pr_o_r_12.log 2>&1"),
        # malformed Bash payloads
        {"tool_name": "Bash"},
        _bash(12),
        {"tool_name": "Bash", "tool_input": "mcp-coder gh-tool merge-pr 12"},
        # a read-only command, which normal permission handling auto-accepts
        _bash("echo waiting"),
    ],
)
def test_decide_denies(payload: object) -> None:
    assert hook.decide(payload) == hook.DENY


@pytest.mark.parametrize(
    "payload",
    [
        {"tool_name": "mcp__mcp-workspace__git_push", "tool_input": {}},
        [],
    ],
)
def test_decide_abstains(payload: object) -> None:
    assert hook.decide(payload) is None


def _run_main(
    raw: bytes, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw)))
    code = hook.main()
    return code, capsys.readouterr().out


def test_main_allowed_payload_prints_allow(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = json.dumps(_bash(_MERGE_PR)).encode("utf-8")
    code, out = _run_main(raw, monkeypatch, capsys)
    assert code == 0
    assert json.loads(out) == hook.ALLOW


def test_main_refused_payload_prints_deny(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = json.dumps(_bash("gh pr merge 12")).encode("utf-8")
    code, out = _run_main(raw, monkeypatch, capsys)
    assert code == 0
    decision = json.loads(out)
    assert decision == hook.DENY
    assert decision["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize("raw", [b"{", b"\xff"])
def test_main_unreadable_input_prints_nothing(
    raw: bytes, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run_main(raw, monkeypatch, capsys)
    assert code == 0
    assert out == ""
