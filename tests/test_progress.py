"""Sync progress: collect.py reports what it is doing, the server folds it into /api/status."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import collect  # noqa: E402
import server  # noqa: E402

POSIX = os.name == "posix"


def events(text: str) -> list[dict]:
    return [json.loads(l[len(collect.Progress.PREFIX):]) for l in text.splitlines() if l.startswith(collect.Progress.PREFIX)]


class TestEmitter(unittest.TestCase):
    def capture(self, fn, enabled: bool) -> str:
        buf = io.StringIO()
        env = {"TOKENTAB_PROGRESS": "1"} if enabled else {"TOKENTAB_PROGRESS": ""}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(buf):
            fn()
        return buf.getvalue()

    def test_silent_on_the_command_line(self) -> None:
        out = self.capture(lambda: (collect.PROGRESS.plan(["a"]), collect.PROGRESS.step("a", "list", "running", "x")), enabled=False)
        self.assertEqual(out, "")

    def test_emits_one_json_line_per_event_when_asked(self) -> None:
        out = self.capture(lambda: (collect.PROGRESS.plan(["a", "b"]), collect.PROGRESS.step("a", "fetch", "running", "d", n=1, of=3)), enabled=True)
        evs = events(out)
        self.assertEqual(evs[0], {"t": "plan", "machines": ["a", "b"]})
        self.assertEqual(evs[1], {"t": "step", "machine": "a", "step": "fetch", "status": "running", "detail": "d", "n": 1, "of": 3})

    def test_details_survive_odd_characters(self) -> None:
        out = self.capture(lambda: collect.PROGRESS.step("a", "list", "done", 'quote " and \\ and ü and \n newline'), enabled=True)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertEqual(events(out)[0]["detail"], 'quote " and \\ and ü and \n newline')


class TestFormatting(unittest.TestCase):
    def test_human_bytes_and_plural(self) -> None:
        self.assertEqual(collect.human_bytes(0), "0 B")
        self.assertEqual(collect.human_bytes(1023), "1023 B")
        self.assertEqual(collect.human_bytes(1536), "1.5 KB")
        self.assertEqual(collect.human_bytes(3 * 1024 ** 3), "3.0 GB")
        self.assertEqual(collect.human_bytes(5 * 1024 ** 4), "5120.0 GB")
        self.assertEqual(collect.plural(1, "file"), "1 file")
        self.assertEqual(collect.plural(2, "file"), "2 files")
        self.assertEqual(collect.plural(1500, "file"), "1,500 files")

    def test_describe_sync(self) -> None:
        quiet = {"listed": 40, "unchanged": 40, "new": 0, "changed": 0, "extended": 0, "bytes": 0}
        self.assertEqual(collect.describe_sync(quiet), "Up to date (40 files checked, nothing new)")
        busy = {"listed": 40, "unchanged": 35, "new": 2, "changed": 1, "extended": 2, "bytes": 2048}
        self.assertEqual(collect.describe_sync(busy), "2 new, 1 changed, 2 extended · 2.0 KB · 35 unchanged")

    def test_describe_index(self) -> None:
        self.assertEqual(collect.describe_index({"files": 9, "parsed": 0, "appended": 0, "bytes": 0}), "No new log data (9 logs checked)")
        self.assertEqual(collect.describe_index({"files": 9, "parsed": 1, "appended": 2, "bytes": 1024}), "1 new log, 2 grown · 1.0 KB read")
        self.assertEqual(collect.describe_index({"files": 9, "parsed": 3, "appended": 0, "bytes": 10}), "3 new logs · 10 B read")


class TestServerReducer(unittest.TestCase):
    def fresh(self) -> dict:
        return {"progress": "", "machines": [], "steps": {}}

    def feed(self, state: dict, *evs: dict) -> None:
        for ev in evs:
            self.assertTrue(server.apply_progress_event(state, server.PROGRESS_PREFIX + json.dumps(ev)))

    def test_plan_and_step_lifecycle(self) -> None:
        st = self.fresh()
        self.feed(st, {"t": "plan", "machines": ["here", "there"]},
                  {"t": "step", "machine": "there", "step": "fetch", "status": "running", "detail": "Claude", "n": 1, "of": 4})
        self.assertEqual(st["machines"], ["here", "there"])
        step = st["steps"]["there"]["fetch"]
        self.assertEqual((step["status"], step["n"], step["of"]), ("running", 1, 4))
        self.assertIn("startedAt", step)
        self.assertNotIn("finishedAt", step)
        self.assertEqual(st["progress"], "there: Claude")
        started = step["startedAt"]
        self.feed(st, {"t": "step", "machine": "there", "step": "fetch", "status": "running", "detail": "more", "n": 2, "of": 4})
        self.assertEqual(st["steps"]["there"]["fetch"]["startedAt"], started, "start time is kept while it keeps running")
        self.feed(st, {"t": "step", "machine": "there", "step": "fetch", "status": "done", "detail": "all good", "bytes": 5})
        self.assertEqual(st["steps"]["there"]["fetch"]["status"], "done")
        self.assertIn("finishedAt", st["steps"]["there"]["fetch"])
        self.assertEqual(st["steps"]["there"]["fetch"]["bytes"], 5)

    def test_report_step_sets_a_plain_headline(self) -> None:
        st = self.fresh()
        self.feed(st, {"t": "step", "machine": "*", "step": "write", "status": "running", "detail": "Writing the report"})
        self.assertEqual(st["progress"], "Writing the report")

    def test_non_progress_lines_are_left_alone(self) -> None:
        self.assertFalse(server.apply_progress_event(self.fresh(), "Done: 3 daily rows"))
        self.assertFalse(server.apply_progress_event(self.fresh(), "@@tt"))  # no trailing space: not ours

    def test_malformed_events_are_swallowed_without_changing_state(self) -> None:
        st = self.fresh()
        for line in ("@@tt {not json", "@@tt []", "@@tt 5", '@@tt {"t":"step"}',
                     '@@tt {"t":"step","machine":"m","step":"s","status":"exploding"}',
                     '@@tt {"t":"step","machine":"","step":"s","status":"done"}', '@@tt {"t":"plan","machines":"x"}',
                     '@@tt {"t":"mystery"}'):
            self.assertTrue(server.apply_progress_event(st, line), line)
        self.assertEqual((st["machines"], st["steps"]), ([], {}))

    def test_sizes_are_bounded_and_unknown_fields_ignored(self) -> None:
        st = self.fresh()
        self.feed(st, {"t": "plan", "machines": [f"m{i}" for i in range(500)]},
                  {"t": "step", "machine": "m" * 500, "step": "x" * 500, "status": "done", "detail": "d" * 5000, "evil": "no", "n": "str"})
        self.assertEqual(len(st["machines"]), 64)
        (machine,) = st["steps"]
        self.assertEqual(len(machine), 80)
        step = next(iter(st["steps"][machine].values()))
        self.assertEqual(len(step["detail"]), 200)
        self.assertNotIn("evil", step)
        self.assertNotIn("n", step)


@unittest.skipUnless(POSIX, "uses sh to stand in for the remote and a throw-away script for collect.py")
class TestServerRunsCollect(unittest.TestCase):
    def test_steps_reach_the_status_and_stay_out_of_the_summary(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            script = pathlib.Path(td) / "fake_collect.py"
            script.write_text(textwrap.dedent('''
                import os, json
                assert os.environ.get("TOKENTAB_PROGRESS") == "1"
                def ev(**k): print("@@tt " + json.dumps(k), flush=True)
                ev(t="plan", machines=["here", "there"])
                ev(t="step", machine="there", step="list", status="running", detail="Connecting")
                ev(t="step", machine="there", step="list", status="done", detail="12 files")
                print("Collecting there...")
                print("Done: 1 daily rows, 0 sessions")
            '''))
            with mock.patch.object(server, "COLLECT_PY", script):
                started, _ = server._start_refresh()
                self.assertTrue(started)
                deadline = time.time() + 20
                while time.time() < deadline:
                    with server._lock:
                        if not server._state["running"]:
                            break
                    time.sleep(0.05)
            with server._lock:
                st = json.loads(json.dumps(server._state))
            self.assertFalse(st["running"])
            self.assertEqual(st["lastExitCode"], 0)
            self.assertEqual(st["lastSummary"], "Done: 1 daily rows, 0 sessions")
            self.assertEqual(st["machines"], ["here", "there"])
            self.assertEqual(st["steps"]["there"]["list"]["detail"], "12 files")
            self.assertEqual(st["progress"], "", "cleared once the run ends")

    def test_a_new_run_starts_from_a_clean_slate(self) -> None:
        with server._lock:
            server._state["steps"] = {"old": {"list": {"status": "done"}}}
            server._state["machines"] = ["old"]
            server._state["running"] = False
        with mock.patch.object(server.threading, "Thread"):   # do not actually run collect.py
            started, snap = server._start_refresh()
        try:
            self.assertTrue(started)
            self.assertEqual((snap["steps"], snap["machines"]), ({}, []))
            second, _ = server._start_refresh()
            self.assertFalse(second, "a second request while one is running is refused")
        finally:
            with server._lock:
                server._state["running"] = False


@unittest.skipUnless(POSIX, "the fake remote runs commands through sh")
class TestSyncReportsProgress(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = pathlib.Path(self._tmp.name)
        self.remote = base / "home"
        (self.remote / ".claude" / "projects" / "p").mkdir(parents=True)
        for p in (mock.patch.dict(os.environ, {"HOME": str(self.remote), "TOKENTAB_PROGRESS": "1"}),
                  mock.patch.object(collect, "CACHE", base / "cache"),
                  mock.patch.object(collect, "ssh_argv", lambda h, t, c: ["sh", "-c", c])):
            p.start()
            self.addCleanup(p.stop)
        collect.LAST_SYNC.clear()

    def sync(self) -> list[dict]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            collect.sync_remote_host("box")
        return events(buf.getvalue())

    def test_steps_run_in_order_and_summarise_the_transfer(self) -> None:
        (self.remote / ".claude" / "projects" / "p" / "a.jsonl").write_bytes(b"x" * 100)
        evs = self.sync()
        keys = [(e["step"], e["status"]) for e in evs if e["t"] == "step"]
        self.assertEqual(keys[0], ("list", "running"))
        self.assertIn(("list", "done"), keys)
        self.assertEqual(keys[-1], ("fetch", "done"))
        self.assertLess(keys.index(("list", "done")), keys.index(("fetch", "running")))
        final = [e for e in evs if e["step"] == "fetch"][-1]
        self.assertEqual(final["detail"], "1 new · 100 B · 0 unchanged")
        last = collect.LAST_SYNC["box"]
        self.assertEqual((last["new"], last["unchanged"], last["bytes"], last["listed"]), (1, 0, 100, 1))
        self.assertIn("seconds", last)
        self.assertIn("at", last)

    def test_a_quiet_sync_says_so(self) -> None:
        (self.remote / ".claude" / "projects" / "p" / "a.jsonl").write_bytes(b"x" * 100)
        self.sync()
        evs = self.sync()
        self.assertEqual([e for e in evs if e["step"] == "fetch"][-1]["detail"], "Up to date (1 file checked, nothing new)")
        self.assertEqual(collect.LAST_SYNC["box"]["bytes"], 0)

    def test_an_unreachable_host_is_reported_as_an_error_or_a_warning(self) -> None:
        with mock.patch.object(collect, "ssh_argv", lambda h, t, c: ["sh", "-c", "exit 255"]):
            evs = self.sync()
        self.assertEqual([(e["step"], e["status"]) for e in evs if e["t"] == "step"][-1], ("list", "error"))
        (self.remote / ".claude" / "projects" / "p" / "a.jsonl").write_bytes(b"x")
        self.sync()
        with mock.patch.object(collect, "ssh_argv", lambda h, t, c: ["sh", "-c", "exit 255"]):
            evs = self.sync()
        self.assertEqual([(e["step"], e["status"]) for e in evs if e["t"] == "step"][-2:], [("list", "warn"), ("fetch", "skipped")])


if __name__ == "__main__":
    unittest.main()
