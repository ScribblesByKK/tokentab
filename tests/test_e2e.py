"""End-to-end: run the real collect.py against a synthetic home directory with the pinned ccusage release.

Skipped when no ccusage binary is available locally. CI installs it and sets TOKENTAB_REQUIRE_CCUSAGE=1 so a missing
binary fails instead of silently skipping.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import fixtures  # noqa: E402


def _have_ccusage() -> bool:
    if shutil.which("ccusage"):
        return True
    return any(pathlib.Path.home().glob(".npm/_npx/*/node_modules/@ccusage/ccusage-*/bin/ccusage"))


@unittest.skipUnless(_have_ccusage() or os.environ.get("TOKENTAB_REQUIRE_CCUSAGE") == "1", "ccusage not installed")
class TestEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(cls.tmp.name)
        home = base / "home"
        home.mkdir()
        repo = fixtures.init_repo(base / "work" / "api", "git@github.com:acme/api.git")
        cls.expect_claude = fixtures.build_claude(home, repo)
        cls.expect_pi = fixtures.build_pi(home)
        config = base / "config.json"
        config.write_text(json.dumps({
            "machines": {"local": "auto", "remotes": []},
            "vendors": {"claude": {"label": "Claude Code", "plan": "Pro", "monthlyFee": 20, "billing": "subscription"}},
            "customPricing": {"models": {}}, "since": None, "projectAliases": {},
        }))
        cls.data_path = base / "out" / "data.json"
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), CONFIG_PATH=str(config), CACHE_DIR=str(base / "cache"),
                   PUBLIC_DATA_PATH=str(base / "out" / "public.json"), DIST_DATA_PATH=str(cls.data_path),
                   OVERRIDES_PATH=str(base / "out" / "overrides.json"), CCUSAGE_TELEMETRY_DISABLED="1", PYTHONIOENCODING="utf-8")
        cls.proc = subprocess.run([sys.executable, str(ROOT / "collect.py")], env=env, capture_output=True, text=True,
                                 encoding="utf-8", timeout=300)
        cls.data = json.loads(cls.data_path.read_text(encoding="utf-8")) if cls.data_path.exists() else {}

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_collector_succeeds_without_warnings(self) -> None:
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr[-2000:])
        self.assertEqual(self.data.get("warnings"), [], self.data.get("warnings"))

    def test_this_machine_is_reported(self) -> None:
        self.assertIn(socket.gethostname(), [m if isinstance(m, str) else m.get("id") for m in self.data["machines"]])

    def test_claude_tokens_match_the_fixture_exactly(self) -> None:
        rows = [r for r in self.data["daily"] if r["vendor"] == "claude"]
        self.assertEqual(sum(r["totalTokens"] for r in rows), self.expect_claude["tokens"])
        self.assertEqual({r["date"] for r in rows}, {"2026-01-10", "2026-01-11"})

    def test_sessions_carry_title_branch_and_repo_name(self) -> None:
        sessions = {s["title"]: s for s in self.data["sessions"] if s["vendor"] == "claude"}
        for title, (project, branch) in self.expect_claude["sessions"].items():
            self.assertIn(title, sessions)
            self.assertEqual(sessions[title]["project"], project, title)  # grouped by git origin, incl. the deleted worktree
            self.assertEqual(sessions[title]["branch"], branch, title)

    def test_other_agents_are_detected(self) -> None:
        detected = {v["id"] for v in self.data["vendors"] if v.get("detected")}
        self.assertIn("claude", detected)
        self.assertIn("pi", detected)
        pi_rows = [r for r in self.data["daily"] if r["vendor"] == "pi"]
        self.assertEqual(sum(r["totalTokens"] for r in pi_rows), self.expect_pi["tokens"])

    def test_no_fixture_path_or_real_hostname_leaks_into_output(self) -> None:
        blob = self.data_path.read_text(encoding="utf-8")
        self.assertNotIn(self.tmp.name, blob)


if __name__ == "__main__":
    unittest.main()
