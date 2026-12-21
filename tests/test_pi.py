"""pi-agent sessions: read directly, so each session gets its project from its cwd."""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest
from collections import defaultdict
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import collect  # noqa: E402
import fixtures  # noqa: E402


def _assistant(ts: str, model: str, inp: int, out: int, cr: int = 0, cost: float | None = 0.0) -> dict:
    usage = {"input": inp, "output": out, "cacheRead": cr, "cacheWrite": 0, "totalTokens": inp + out + cr}
    if cost is not None:
        usage["cost"] = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": cost}
    return {"type": "message", "id": ts, "timestamp": ts,
            "message": {"role": "assistant", "content": [{"type": "text", "text": "ok"}], "model": model,
                        "provider": "llama", "usage": usage}}


class TestPiSessions(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = pathlib.Path(self._tmp.name)
        self.home = self.base / "home"
        self.repo = fixtures.init_repo(self.base / "work" / "api", "git@github.com:acme/api.git")
        p = mock.patch.object(collect, "ORIGINS_CACHE_PATH", self.base / "origins.json")
        p.start()
        self.addCleanup(p.stop)

    def write_session(self, folder: str, sid: str, cwd: str, rows: list[dict], title: str | None = "Fix the parser") -> None:
        lines = [{"type": "session", "version": 3, "id": sid, "timestamp": "2026-01-12T10:00:00.000Z", "cwd": cwd},
                 {"type": "model_change", "id": "m", "provider": "llama", "modelId": "demo/model-4b"}]
        if title is not None:
            lines.append({"type": "message", "id": "u", "timestamp": "2026-01-12T10:00:01.000Z",
                          "message": {"role": "user", "content": [{"type": "text", "text": title + "\nmore detail"}]}})
        lines += rows
        d = self.home / ".pi" / "agent" / "sessions" / folder
        d.mkdir(parents=True, exist_ok=True)
        (d / f"2026-01-12T10-00-00-000Z_{sid}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")

    def collect(self, since: str | None = None, pricing: dict | None = None):
        daily, sessions, unpriced = [], [], set()
        hourly = defaultdict(lambda: {"tokens": 0, "events": 0, "cost": 0.0})
        found = collect.collect_pi_for_machine("me", self.home, since, {}, pricing or {}, collect.OriginResolver("me", {}),
                                               True, daily, sessions, hourly, unpriced)
        return found, daily, sessions, hourly, unpriced

    def test_session_gets_project_from_its_git_cwd_and_a_title(self) -> None:
        self.write_session("--work-api--", "s1", str(self.repo), [
            _assistant("2026-01-12T10:00:05.000Z", "demo/model-4b", 100, 50),
            _assistant("2026-01-12T10:00:09.000Z", "demo/model-4b", 10, 5, cr=100),
        ])
        found, daily, sessions, hourly, unpriced = self.collect()
        self.assertTrue(found)
        self.assertEqual(len(sessions), 1)
        s = sessions[0]
        self.assertEqual((s["id"], s["vendor"], s["project"], s["title"]), ("s1", "pi", "api", "Fix the parser"))
        self.assertEqual(s["totalTokens"], 265)
        self.assertEqual(s["models"], ["[pi] demo/model-4b"])
        self.assertEqual([(r["project"], r["model"], r["totalTokens"]) for r in daily], [("api", "[pi] demo/model-4b", 265)])
        self.assertEqual(sum(b["events"] for b in hourly.values()), 2)
        self.assertEqual(unpriced, set())

    def test_non_git_cwd_uses_its_folder_name(self) -> None:
        self.write_session("sentry-run-1", "s2", "/Sentry", [_assistant("2026-01-12T10:00:05.000Z", "m", 1, 1)])
        _, daily, sessions, _, _ = self.collect()
        self.assertEqual(sessions[0]["project"], "Sentry")
        self.assertEqual(daily[0]["project"], "Sentry")

    def test_title_falls_back_to_the_session_id(self) -> None:
        self.write_session("x", "abcdef123456", "/Sentry", [_assistant("2026-01-12T10:00:05.000Z", "m", 1, 1)], title=None)
        self.assertEqual(self.collect()[2][0]["title"], "abcdef12")

    def test_since_filters_by_day(self) -> None:
        self.write_session("x", "s3", "/Sentry", [
            _assistant("2026-01-10T10:00:00.000Z", "m", 1000, 0),
            _assistant("2026-01-12T10:00:00.000Z", "m", 7, 0),
        ])
        _, daily, sessions, _, _ = self.collect(since="20260111")
        self.assertEqual(sum(r["totalTokens"] for r in daily), 7)
        self.assertEqual(sessions[0]["totalTokens"], 7)

    def test_pi_cost_is_kept_and_custom_pricing_fills_a_zero(self) -> None:
        self.write_session("x", "s4", "/Sentry", [
            _assistant("2026-01-12T10:00:00.000Z", "paid", 1000, 0, cost=0.25),
            _assistant("2026-01-12T10:00:01.000Z", "local", 1_000_000, 0, cost=0.0),
        ])
        pricing = {"models": {"[pi] local": {"input": 2.0, "output": 0, "cacheRead": 0, "cacheWrite": 0}}}
        _, daily, sessions, _, unpriced = self.collect(pricing=pricing)
        by_model = {r["model"]: r["cost"] for r in daily}
        self.assertAlmostEqual(by_model["[pi] paid"], 0.25)
        self.assertAlmostEqual(by_model["[pi] local"], 2.0)
        self.assertEqual(unpriced, set())

    def test_missing_cost_is_reported_as_unpriced(self) -> None:
        self.write_session("x", "s5", "/Sentry", [_assistant("2026-01-12T10:00:00.000Z", "mystery", 5, 5, cost=None)])
        _, daily, _, _, unpriced = self.collect()
        self.assertEqual(unpriced, {"[pi] mystery"})
        self.assertTrue(daily[0]["unpriced"])

    def test_garbage_lines_and_empty_folders_are_ignored(self) -> None:
        self.write_session("x", "s6", "/Sentry", [_assistant("2026-01-12T10:00:00.000Z", "m", 3, 3)])
        f = next((self.home / ".pi/agent/sessions/x").glob("*.jsonl"))
        f.write_text(f.read_text() + "not json\n[1,2]\n")
        (self.home / ".pi/agent/sessions/empty").mkdir()
        _, daily, sessions, _, _ = self.collect()
        self.assertEqual((len(sessions), sum(r["totalTokens"] for r in daily)), (1, 6))

    def test_no_sessions_folder(self) -> None:
        self.assertFalse(self.collect()[0])


if __name__ == "__main__":
    unittest.main()
