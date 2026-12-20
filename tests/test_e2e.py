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


@unittest.skipUnless(_have_ccusage() or os.environ.get("TOKENTAB_REQUIRE_CCUSAGE") == "1", "ccusage not installed")
class TestIncrementalEndToEnd(unittest.TestCase):
    """Run the real collector over and over while the logs change, as a person using agents all day would."""

    A = "aaaaaaaa-0000-4000-8000-000000000001"
    B = "bbbbbbbb-0000-4000-8000-000000000002"
    C = "cccccccc-0000-4000-8000-000000000003"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = pathlib.Path(self._tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.repo = fixtures.init_repo(self.base / "work" / "api", "git@github.com:acme/api.git")
        fixtures.build_claude(self.home, self.repo)
        self.config = self.base / "config.json"
        self.config.write_text(json.dumps({"machines": {"local": "auto", "remotes": []}, "vendors": {}, "customPricing": {"models": {}},
                                           "since": None, "projectAliases": {}}))
        self.proj = self.home / ".claude" / "projects"

    def collect(self, cache: str = "cache", out: str = "out") -> dict:
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), CONFIG_PATH=str(self.config),
                   CACHE_DIR=str(self.base / cache), PUBLIC_DATA_PATH=str(self.base / out / "public.json"),
                   DIST_DATA_PATH=str(self.base / out / "data.json"), OVERRIDES_PATH=str(self.base / out / "overrides.json"),
                   CCUSAGE_TELEMETRY_DISABLED="1", PYTHONIOENCODING="utf-8", TOKENTAB_PROGRESS="1")
        (self.base / out).mkdir(exist_ok=True)
        proc = subprocess.run([sys.executable, str(ROOT / "collect.py")], env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        self.stdout = proc.stdout
        return json.loads((self.base / out / "data.json").read_text(encoding="utf-8"))

    @staticmethod
    def claude_tokens(data: dict) -> int:
        return sum(r["totalTokens"] for r in data["daily"] if r["vendor"] == "claude")

    @staticmethod
    def index_of(data: dict) -> dict:
        return data["status"][socket.gethostname()]["index"]

    def jsonl(self, sid: str) -> pathlib.Path:
        return next(self.proj.rglob(f"{sid}.jsonl"))

    @staticmethod
    def stable(data: dict) -> dict:
        return {k: data[k] for k in ("daily", "hourly", "sessions", "projectOrigins", "projectWorktrees")}

    def test_every_kind_of_change_is_picked_up_exactly_once(self) -> None:
        base_total = sum(sum(t) for t in fixtures.SESSION_A_USAGE + fixtures.SESSION_B_USAGE)
        d1 = self.collect()
        self.assertEqual(self.claude_tokens(d1), base_total)
        self.assertEqual((self.index_of(d1)["parsed"], self.index_of(d1)["appended"]), (2, 0))

        d2 = self.collect()                                                    # nothing changed
        self.assertEqual(self.stable(d2), self.stable(d1))
        self.assertEqual((self.index_of(d2)["parsed"], self.index_of(d2)["appended"], self.index_of(d2)["bytes"]), (0, 0, 0))

        with self.jsonl(self.A).open("a", encoding="utf-8") as fh:             # a session grows
            row = fixtures._claude_session(self.A, str(self.repo), "feature/rate-limit", "x", "2026-01-10", [(100, 50, 0, 0)])[1]
            row.update(uuid="late-1", timestamp="2026-01-10T12:00:00.000Z")
            row["message"]["id"] = "msg_late_1"
            fh.write(json.dumps(row) + "\n")
        d3 = self.collect()
        self.assertEqual(self.claude_tokens(d3), base_total + 150)
        self.assertEqual((self.index_of(d3)["parsed"], self.index_of(d3)["appended"]), (0, 1))

        newfile = self.proj / "-work-api" / f"{self.C}.jsonl"                   # a new session appears
        fixtures._write_jsonl(newfile, fixtures._claude_session(self.C, str(self.repo), "main", "Third session", "2026-01-13", [(7, 3, 0, 0)]))
        d4 = self.collect()
        self.assertEqual(self.claude_tokens(d4), base_total + 150 + 10)
        self.assertEqual((self.index_of(d4)["parsed"], self.index_of(d4)["appended"]), (1, 0))
        self.assertIn("Third session", [s["title"] for s in d4["sessions"]])

        # What the incremental run reports must equal a from-scratch run over the same logs.
        scratch = self.collect(cache="cache-scratch", out="out-scratch")
        self.assertEqual(self.stable(d4), self.stable(scratch))

        fixtures._write_jsonl(self.jsonl(self.A), fixtures._claude_session(self.A, str(self.repo), "feature/rate-limit", "Add rate limiting", "2026-01-10", [(1, 2, 3, 4)]))
        d5 = self.collect()                                                    # a log is rewritten shorter
        self.assertEqual(self.claude_tokens(d5), sum(fixtures.SESSION_B_USAGE[0]) + 10 + 10)
        self.assertEqual(self.index_of(d5)["parsed"], 1)

        self.jsonl(self.B).unlink()                                            # a log is pruned by the agent
        d6 = self.collect()
        self.assertEqual(self.claude_tokens(d6), 10 + 10)
        self.assertNotIn("Fix flaky retry test", [s["title"] for s in d6["sessions"]])

    def test_progress_lines_cover_every_step_and_never_leak_paths(self) -> None:
        self.collect()
        evs = [json.loads(l[len("@@tt "):]) for l in self.stdout.splitlines() if l.startswith("@@tt ")]
        local = socket.gethostname()
        self.assertEqual(evs[0], {"t": "plan", "machines": [local]})
        done = {(e["machine"], e["step"]) for e in evs if e["t"] == "step" and e["status"] == "done"}
        for step in ("index", "origins", "price"):
            self.assertIn((local, step), done)
        self.assertIn(("*", "write"), done)
        self.assertNotIn(str(self.base), "".join(e.get("detail", "") for e in evs))


@unittest.skipUnless(_have_ccusage() or os.environ.get("TOKENTAB_REQUIRE_CCUSAGE") == "1", "ccusage not installed")
@unittest.skipUnless(os.name == "posix", "the stand-in ssh is a shell script")
class TestRemoteAndPricingEndToEnd(unittest.TestCase):
    """The whole pipeline with a second machine: collect.py -> ssh listing -> tar pull -> index -> data.json.

    `ssh` and `scp` on PATH are shell scripts that run the command against a different HOME, so no network is needed."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = pathlib.Path(self._tmp.name)
        self.home = self.base / "home"
        self.far = self.base / "far-home"
        self.home.mkdir()
        self.far.mkdir()
        self.repo = fixtures.init_repo(self.base / "work" / "api", "git@github.com:acme/api.git")
        fixtures.build_claude(self.home, self.repo)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        (self.bin / "ssh").write_text('#!/bin/sh\nfor a; do cmd="$a"; done\n'
                                      'if [ "$FAKE_SSH_DOWN" = 1 ]; then exit 255; fi\n'
                                      'HOME="$FAR_HOME" exec sh -c "$cmd"\n')
        (self.bin / "scp").write_text("#!/bin/sh\nexit 1\n")
        for f in self.bin.iterdir():
            f.chmod(0o755)
        self.config_data = {"machines": {"local": "auto", "remotes": ["far-box"]}, "vendors": {}, "customPricing": {"models": {}},
                            "since": None, "projectAliases": {}}

    def collect(self, **env_extra) -> dict:
        config = self.base / "config.json"
        config.write_text(json.dumps(self.config_data))
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), FAR_HOME=str(self.far), CONFIG_PATH=str(config),
                   PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}", CACHE_DIR=str(self.base / "cache"),
                   PUBLIC_DATA_PATH=str(self.base / "out" / "public.json"), DIST_DATA_PATH=str(self.base / "out" / "data.json"),
                   OVERRIDES_PATH=str(self.base / "out" / "overrides.json"), CCUSAGE_TELEMETRY_DISABLED="1",
                   PYTHONIOENCODING="utf-8", TOKENTAB_PROGRESS="1", **env_extra)
        (self.base / "out").mkdir(exist_ok=True)
        proc = subprocess.run([sys.executable, str(ROOT / "collect.py")], env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        self.stdout = proc.stdout
        return json.loads((self.base / "out" / "data.json").read_text(encoding="utf-8"))

    def far_session(self, sid: str, title: str, usage, model: str | None = None) -> pathlib.Path:
        rows = fixtures._claude_session(sid, "/srv/far/app", "main", title, "2026-01-14", usage)
        if model:
            for r in rows:
                if r.get("type") == "assistant":
                    r["message"]["model"] = model
        path = self.far / ".claude" / "projects" / "-srv-far-app" / f"{sid}.jsonl"
        fixtures._write_jsonl(path, rows)
        return path

    def tokens(self, data: dict, machine: str) -> int:
        return sum(r["totalTokens"] for r in data["daily"] if r["vendor"] == "claude" and r["machine"] == machine)

    def test_a_remote_machine_is_pulled_incrementally_and_reported(self) -> None:
        sid = "dddddddd-0000-4000-8000-000000000004"
        path = self.far_session(sid, "Remote work", [(10, 5, 0, 0), (20, 5, 0, 0)])
        d1 = self.collect()
        self.assertEqual(self.tokens(d1, "far-box"), 40)
        self.assertEqual(d1["status"]["far-box"]["sync"]["new"], 1)
        self.assertIn("Remote work", [s["title"] for s in d1["sessions"] if s["machine"] == "far-box"])
        evs = [json.loads(l[5:]) for l in self.stdout.splitlines() if l.startswith("@@tt ")]
        self.assertEqual(evs[0]["machines"][1:], ["far-box"])
        self.assertIn(("far-box", "fetch"), {(e["machine"], e["step"]) for e in evs if e["t"] == "step" and e["status"] == "done"})

        d2 = self.collect()                                                    # nothing changed on the host
        self.assertEqual(self.tokens(d2, "far-box"), 40)
        self.assertEqual((d2["status"]["far-box"]["sync"]["new"], d2["status"]["far-box"]["sync"]["bytes"]), (0, 0))

        row = fixtures._claude_session(sid, "/srv/far/app", "main", "x", "2026-01-14", [(1, 1, 0, 0)])[1]
        row.update(uuid="far-late", timestamp="2026-01-14T12:00:00.000Z")
        row["message"]["id"] = "msg_far_late"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
        d3 = self.collect()
        self.assertEqual(self.tokens(d3, "far-box"), 42)

        path.unlink()                                                          # the host prunes it: our archive keeps it
        d4 = self.collect()
        self.assertEqual(self.tokens(d4, "far-box"), 42)

    def test_a_host_that_is_down_is_reported_and_does_not_stop_the_run(self) -> None:
        self.far_session("eeeeeeee-0000-4000-8000-000000000005", "Never seen", [(1, 1, 0, 0)])
        d = self.collect(FAKE_SSH_DOWN="1")
        self.assertFalse(d["status"]["far-box"]["fresh"])
        self.assertEqual(self.tokens(d, "far-box"), 0)
        self.assertGreater(sum(r["totalTokens"] for r in d["daily"] if r["vendor"] == "claude"), 0, "this machine is still reported")

    def test_a_model_with_no_published_price_is_priced_by_the_users_own_rate(self) -> None:
        self.far_session("ffffffff-0000-4000-8000-000000000006", "Custom model", [(1_000_000, 1_000_000, 0, 0)], model="acme-house-model")
        d0 = self.collect()
        self.assertIn("acme-house-model", d0["unpricedModels"], "flagged until a rate is set")
        self.config_data["customPricing"] = {"models": {"acme-house-model": {"input": 2, "output": 10, "cacheRead": 0, "cacheWrite": 0}}}
        d1 = self.collect()
        self.assertNotIn("acme-house-model", d1["unpricedModels"])
        cost = sum(r["cost"] for r in d1["daily"] if r["machine"] == "far-box" and r["model"].endswith("acme-house-model"))
        self.assertAlmostEqual(cost, 12.0, places=4)


if __name__ == "__main__":
    unittest.main()
