"""Synthetic agent-log fixtures. Nothing here is real data: names, paths, prompts and ids are invented.

Add a new agent by writing a `build_<agent>(home, ...)` function that lays its logs out under a fake home directory and
returning what the test should expect. The end-to-end test then runs collect.py against that home.
"""
from __future__ import annotations

import json
import pathlib
import subprocess

CLAUDE_MODEL = "claude-sonnet-4-20250514"

# Tokens per assistant message: (input, output, cache_read, cache_creation)
SESSION_A_USAGE = [(1200, 800, 5000, 3000), (900, 450, 8000, 0)]
SESSION_B_USAGE = [(500, 300, 0, 2000)]


def _write_jsonl(path: pathlib.Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def _claude_session(session_id: str, cwd: str, branch: str, title: str, day: str, usage: list[tuple[int, int, int, int]]) -> list[dict]:
    rows: list[dict] = [{
        "type": "user", "sessionId": session_id, "cwd": cwd, "gitBranch": branch, "version": "2.0.0",
        "timestamp": f"{day}T09:00:00.000Z", "uuid": f"{session_id}-u0", "parentUuid": None,
        "message": {"role": "user", "content": "please help"},
    }]
    for i, (inp, out, cr, cw) in enumerate(usage):
        rows.append({
            "type": "assistant", "sessionId": session_id, "cwd": cwd, "gitBranch": branch, "version": "2.0.0",
            "timestamp": f"{day}T09:{10 + i:02d}:00.000Z", "uuid": f"{session_id}-a{i}", "parentUuid": f"{session_id}-u{i}",
            "requestId": f"req_{session_id}_{i}",
            "message": {
                "id": f"msg_{session_id}_{i}", "type": "message", "role": "assistant", "model": CLAUDE_MODEL,
                "content": [{"type": "text", "text": "ok"}],
                "usage": {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cr,
                          "cache_creation_input_tokens": cw},
            },
        })
    rows.append({"type": "ai-title", "aiTitle": title, "sessionId": session_id})
    return rows


def init_repo(path: pathlib.Path, origin: str) -> pathlib.Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "remote", "add", "origin", origin], check=True)
    return path


def build_claude(home: pathlib.Path, repo: pathlib.Path) -> dict:
    """One real-looking repo with origin acme/api, and a session whose working directory has since been deleted."""
    proj = home / ".claude" / "projects"
    cwd_a = str(repo)
    cwd_b = str(repo / ".claude" / "worktrees" / "agent-ab12")  # deleted worktree: must still group under the repo
    _write_jsonl(proj / "-work-api" / "aaaaaaaa-0000-4000-8000-000000000001.jsonl",
                 _claude_session("aaaaaaaa-0000-4000-8000-000000000001", cwd_a, "feature/rate-limit", "Add rate limiting", "2026-01-10", SESSION_A_USAGE))
    _write_jsonl(proj / "-work-api--claude-worktrees-agent-ab12" / "bbbbbbbb-0000-4000-8000-000000000002.jsonl",
                 _claude_session("bbbbbbbb-0000-4000-8000-000000000002", cwd_b, "agent/ab12", "Fix flaky retry test", "2026-01-11", SESSION_B_USAGE))
    total = lambda u: sum(sum(t) for t in u)  # noqa: E731
    return {
        "tokens": total(SESSION_A_USAGE) + total(SESSION_B_USAGE),
        "sessions": {"Add rate limiting": ("api", "feature/rate-limit"), "Fix flaky retry test": ("api", "agent/ab12")},
    }


def build_pi(home: pathlib.Path) -> dict:
    sid = "01a00000-0000-7000-8000-000000000003"
    rows = [
        {"type": "session", "version": 3, "id": sid, "timestamp": "2026-01-12T10:00:00.000Z", "cwd": str(home)},
        {"type": "model_change", "id": "m1", "parentId": None, "timestamp": "2026-01-12T10:00:01.000Z", "provider": "local", "modelId": "demo/model-4b"},
        {"type": "message", "id": "m2", "parentId": "m1", "timestamp": "2026-01-12T10:00:05.000Z", "message": {
            "role": "assistant", "content": [{"type": "text", "text": "hello"}], "api": "openai-completions", "provider": "local",
            "model": "demo/model-4b", "timestamp": 1768212005000,
            "usage": {"input": 100, "output": 50, "cacheRead": 0, "cacheWrite": 0, "reasoning": 0, "totalTokens": 150,
                      "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": 0}}}},
    ]
    _write_jsonl(home / ".pi" / "agent" / "sessions" / "--home--" / f"2026-01-12T10-00-00-000Z_{sid}.jsonl", rows)
    return {"tokens": 150}
