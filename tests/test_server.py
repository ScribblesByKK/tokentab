"""server.py in-process: every route, the overrides store, host discovery, the collect runner, startup rules."""
from __future__ import annotations

import base64
import functools
import gzip
import http.server
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402


class ServerCase(unittest.TestCase):
    """A real HTTP server on a free port, serving a throwaway dist/ with paths patched into the module."""

    password = ""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = pathlib.Path(self._tmp.name)
        (self.dir / "dist" / "sub").mkdir(parents=True)
        (self.dir / "dist" / "index.html").write_text("<!doctype html><title>t</title>")
        (self.dir / "dist" / "sub" / "x.txt").write_text("x")
        for name, value in (("DATA_FILE", self.dir / "data.json"), ("OVERRIDES_FILE", self.dir / "ov" / "overrides.json"),
                            ("CONFIG_FILE", self.dir / "config.json"), ("AUTH_PASSWORD", self.password)):
            p = mock.patch.object(server, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(server._state, {"running": False, "machines": [], "steps": {}, "progress": "", "lastError": ""})
        p.start()
        self.addCleanup(p.stop)
        handler = functools.partial(server.DashboardHandler, directory=str(self.dir / "dist"))
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        p = mock.patch.object(server.DashboardHandler, "log_message", lambda *a, **k: None)
        p.start()
        self.addCleanup(p.stop)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def req(self, path: str, method: str = "GET", body: bytes | None = None, headers: dict | None = None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, data=body, headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def json(self, path: str, method: str = "GET", payload=None, headers=None):
        body = None if payload is None else (payload if isinstance(payload, bytes) else json.dumps(payload).encode())
        code, hdrs, raw = self.req(path, method, body, {"Content-Type": "application/json", **(headers or {})})
        return code, json.loads(raw or b"null")


class TestRoutes(ServerCase):
    def test_static_files_get_security_headers_and_directories_are_never_listed(self) -> None:
        code, hdrs, body = self.req("/sub/x.txt")
        self.assertEqual((code, body), (200, b"x"))
        self.assertIn("Content-Security-Policy", hdrs)
        self.assertEqual(self.req("/sub/")[0], 404)
        self.assertEqual(self.req("/nope.html")[0], 404)
        code, hdrs, _ = self.req("/index.html", "HEAD")
        self.assertEqual(code, 200)
        self.assertEqual(self.req("/", "HEAD", headers={"Host": "evil.example"})[0], 403)

    def test_data_json_is_served_uncached_or_404(self) -> None:
        self.assertEqual(self.json("/data.json")[0], 404)
        server.DATA_FILE.write_text('{"a": 1}')
        code, hdrs, body = self.req("/data.json?x=1")
        self.assertEqual((code, json.loads(body)), (200, {"a": 1}))
        self.assertEqual(hdrs["Cache-Control"], "no-store")
        self.assertEqual(hdrs["Vary"], "Accept-Encoding")
        self.assertNotIn("Content-Encoding", hdrs)

    def test_data_json_gzip_negotiation_and_cache_invalidation(self) -> None:
        first_payload = {"rows": [{"date": "2026-12-26", "model": "opus-4", "cost": 1.23}] * 50}
        server.DATA_FILE.write_text(json.dumps(first_payload))
        code, hdrs, gz_body = self.req("/data.json", headers={"Accept-Encoding": "deflate, gzip"})
        self.assertEqual(code, 200)
        self.assertEqual(hdrs["Content-Encoding"], "gzip")
        self.assertEqual(hdrs["Vary"], "Accept-Encoding")
        self.assertEqual(json.loads(gzip.decompress(gz_body)), first_payload)
        self.assertLess(len(gz_body), len(json.dumps(first_payload).encode()))

        # gzip;q=0 opts out
        code, hdrs, raw_body = self.req("/data.json", headers={"Accept-Encoding": "gzip;q=0, br"})
        self.assertEqual(code, 200)
        self.assertNotIn("Content-Encoding", hdrs)
        self.assertEqual(json.loads(raw_body), first_payload)

        # Updating data.json invalidates the cached compressed body
        second_payload = {"rows": [{"date": "2026-12-27", "model": "sonnet-4", "cost": 2.5}]}
        server.DATA_FILE.write_text(json.dumps(second_payload))
        code, hdrs, gz_body2 = self.req("/data.json", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(code, 200)
        self.assertEqual(hdrs["Content-Encoding"], "gzip")
        self.assertEqual(json.loads(gzip.decompress(gz_body2)), second_payload)

        self.assertFalse(server._accepts_gzip(None))
        self.assertFalse(server._accepts_gzip("br"))
        self.assertFalse(server._accepts_gzip("gzip;q=bad"))
        self.assertTrue(server._accepts_gzip("gzip;q=0.5"))

    def test_status_reports_the_running_state(self) -> None:
        code, st = self.json("/api/status")
        self.assertEqual(code, 200)
        for key in ("running", "machines", "steps", "progress", "lastSummary"):
            self.assertIn(key, st)

    def test_unknown_routes(self) -> None:
        self.assertEqual(self.json("/api/nothing", "POST", {})[0], 404)
        self.assertEqual(self.json("/api/nothing", "DELETE")[0], 404)

    def test_refresh_starts_once_and_a_second_request_is_a_conflict(self) -> None:
        with mock.patch.object(server, "_run_collect") as run:
            code, st = self.json("/api/refresh", "POST", {})
            self.assertEqual(code, 202)
            self.assertTrue(st["running"])
            self.assertEqual(st["progress"], "Starting sync…")
            code, _ = self.json("/api/refresh", "POST", {})
            self.assertEqual(code, 409)
            run.assert_called_once()

    def test_discover_route_returns_the_probe_result(self) -> None:
        with mock.patch.object(server, "discover_hosts_and_vendors", return_value={"local": "x", "hosts": []}):
            self.assertEqual(self.json("/api/discover"), (200, {"local": "x", "hosts": []}))


class TestOverridesApi(ServerCase):
    GOOD = {"vendorOverrides": {"claude": {"plan": "Max", "billing": "subscription", "monthlyFee": 100}},
            "modelRates": {"my-model": {"input": 1, "output": 2}}}

    def test_round_trip_and_delete(self) -> None:
        self.assertEqual(self.json("/api/overrides")[1], {"vendorOverrides": {}, "modelRates": {}})
        code, saved = self.json("/api/overrides", "POST", self.GOOD)
        self.assertEqual(code, 200)
        self.assertEqual(saved["modelRates"]["my-model"], {"input": 1.0, "output": 2.0, "cacheRead": 0.0, "cacheWrite": 0.0})
        self.assertEqual(self.json("/api/overrides")[1], saved)
        self.assertEqual(list(server.OVERRIDES_FILE.parent.glob("*.tmp")), [])
        self.assertEqual(self.json("/api/overrides", "DELETE"), (200, {"vendorOverrides": {}, "modelRates": {}}))
        self.assertFalse(server.OVERRIDES_FILE.exists())
        self.assertEqual(self.json("/api/overrides", "DELETE")[0], 200, "deleting nothing is fine")

    def test_bad_bodies_are_refused(self) -> None:
        self.assertEqual(self.json("/api/overrides", "POST", b"")[0], 400)
        self.assertEqual(self.json("/api/overrides", "POST", b"{nope")[0], 400)
        self.assertEqual(self.json("/api/overrides", "POST", b"x" * 300_000)[0], 400)
        self.assertEqual(self.json("/api/overrides", "POST", {"vendorOverrides": {"c": {"billing": "free"}}})[0], 400)
        self.assertEqual(self.json("/api/overrides", "POST", [1])[0], 400)

    def test_write_and_delete_failures_are_reported(self) -> None:
        with mock.patch.object(server, "_write_overrides", side_effect=OSError("disk")):
            code, body = self.json("/api/overrides", "POST", self.GOOD)
        self.assertEqual(code, 500)
        self.assertIn("disk", body["error"])
        with mock.patch.object(pathlib.Path, "unlink", side_effect=OSError("locked")):
            code, body = self.json("/api/overrides", "DELETE")
        self.assertEqual(code, 500)
        self.assertIn("locked", body["error"])


class TestOverridesValidation(unittest.TestCase):
    def test_accepts_and_normalises(self) -> None:
        out = server._validate_overrides({"vendorOverrides": {"c": {"plan": 5, "monthlyFee": "20"}}, "modelRates": {"m": {"input": "1.5"}}})
        self.assertEqual(out["vendorOverrides"]["c"], {"plan": "5", "monthlyFee": 20.0})
        self.assertEqual(out["modelRates"]["m"]["input"], 1.5)
        self.assertEqual(server._validate_overrides({}), {"vendorOverrides": {}, "modelRates": {}})

    def test_rejects_every_wrong_shape(self) -> None:
        bad = [
            "x", None, [], {"vendorOverrides": []}, {"modelRates": "x"},
            {"vendorOverrides": {"c": "x"}}, {"vendorOverrides": {"c": {"billing": "free"}}},
            {"vendorOverrides": {"c": {"monthlyFee": "abc"}}}, {"vendorOverrides": {"c": {"monthlyFee": -1}}},
            {"vendorOverrides": {"c": {"monthlyFee": float("nan")}}},
            {"modelRates": {"m": "x"}}, {"modelRates": {"m": {"input": "x"}}}, {"modelRates": {"m": {"input": -1}}},
            {"modelRates": {"m": {"output": float("nan")}}},
        ]
        for raw in bad:
            self.assertIsNone(server._validate_overrides(raw), raw)

    def test_reading_a_damaged_file_gives_the_empty_set(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            f = pathlib.Path(td) / "o.json"
            with mock.patch.object(server, "OVERRIDES_FILE", f):
                self.assertEqual(server._read_overrides(), server._empty_overrides())
                f.write_text("{nope")
                with mock.patch("sys.stderr"):
                    self.assertEqual(server._read_overrides(), server._empty_overrides())
                f.write_text('{"vendorOverrides": {"c": {"billing": "free"}}}')
                with mock.patch("sys.stderr"):
                    self.assertEqual(server._read_overrides(), server._empty_overrides())


class TestPasswordMode(ServerCase):
    password = "s3cret"

    def basic(self, pw: str) -> dict:
        return {"Authorization": "Basic " + base64.b64encode(f"user:{pw}".encode()).decode()}

    def test_everything_needs_the_password(self) -> None:
        code, hdrs, _ = self.req("/")
        self.assertEqual(code, 401)
        self.assertIn("Basic", hdrs["WWW-Authenticate"])
        self.assertEqual(self.req("/", headers=self.basic("wrong"))[0], 401)
        self.assertEqual(self.req("/", headers=self.basic("s3cret"))[0], 200)
        self.assertEqual(self.req("/api/status")[0], 401)
        self.assertEqual(self.req("/api/overrides", "DELETE")[0], 401)

    def test_a_correct_password_also_admits_a_reverse_proxys_host_name(self) -> None:
        self.assertEqual(self.req("/", headers={**self.basic("s3cret"), "Host": "tokentab.example"})[0], 200)
        self.assertEqual(self.req("/", headers={"Host": "tokentab.example"})[0], 403)

    def test_state_changing_requests_refuse_cross_site_fetches(self) -> None:
        h = self.basic("s3cret")
        self.assertEqual(self.req("/api/overrides", "DELETE", headers={**h, "Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.req("/api/overrides", "DELETE", headers={**h, "Sec-Fetch-Site": "same-origin"})[0], 200)
        self.assertEqual(self.req("/api/overrides", "DELETE", headers={**h, "Origin": "http://evil.example"})[0], 403)


class TestLogging(unittest.TestCase):
    def test_status_polls_are_not_logged_but_other_requests_are(self) -> None:
        h = server.DashboardHandler.__new__(server.DashboardHandler)
        with mock.patch.object(http.server.SimpleHTTPRequestHandler, "log_message") as base:
            h.log_message("%s", "GET /api/status HTTP/1.1")
            base.assert_not_called()
            h.log_message("%s", "GET /data.json HTTP/1.1")
            base.assert_called_once()
            h.log_message("no args")
            self.assertEqual(base.call_count, 2)


class TestHostDiscovery(unittest.TestCase):
    def test_ssh_config_hosts_skip_wildcards_wake_entries_and_unsafe_names(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            (pathlib.Path(td) / ".ssh").mkdir()
            (pathlib.Path(td) / ".ssh" / "config").write_text(
                "# comment\nHost box other\n  HostName 1.2.3.4\nHost *\nHost web-*\nHost nas-wake\nHost -oProxyCommand=x\nhost Lower\nHostName ignored\n\n")
            with mock.patch.object(pathlib.Path, "home", return_value=pathlib.Path(td)):
                self.assertEqual(server._parse_ssh_config_hosts(), ["Lower", "box", "other"])
            with mock.patch.object(pathlib.Path, "home", return_value=pathlib.Path(td) / "none"):
                self.assertEqual(server._parse_ssh_config_hosts(), [])
            with mock.patch.object(pathlib.Path, "home", return_value=pathlib.Path(td)), \
                    mock.patch.object(pathlib.Path, "read_text", side_effect=OSError("nope")), mock.patch("sys.stderr"):
                self.assertEqual(server._parse_ssh_config_hosts(), [])

    def test_the_local_machine_is_probed_by_looking_at_its_home(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            (pathlib.Path(td) / ".claude" / "projects").mkdir(parents=True)
            with mock.patch.object(pathlib.Path, "home", return_value=pathlib.Path(td)):
                got = server._probe_host_vendors("here", is_local=True)
        self.assertEqual((got["isLocal"], got["reachable"], got["vendors"]), (True, True, ["claude"]))

    def run_probe(self, outputs):
        """outputs: one (returncode, stdout) or exception per ssh call, in order."""
        results = []
        for o in outputs:
            results.append(o if isinstance(o, Exception) else subprocess.CompletedProcess([], o[0], o[1], ""))
        with mock.patch.object(server.subprocess, "run", side_effect=results) as run:
            return server._probe_host_vendors("far"), run

    def test_a_windows_host_answers_the_powershell_probe(self) -> None:
        got, run = self.run_probe([(0, "OS:windows\r\nFOUND:.claude/projects\r\nFOUND:.codex/sessions\r\n")])
        self.assertEqual((got["os"], got["vendors"]), ("windows", ["claude", "codex"]))
        self.assertEqual(run.call_count, 1)

    def test_a_unix_host_answers_the_second_probe(self) -> None:
        got, run = self.run_probe([(1, ""), (0, "OS:Darwin\nFOUND:.claude/projects\nFOUND:.pi/agent/sessions\n")])
        self.assertEqual((got["os"], got["reachable"], got["vendors"]), ("darwin", True, ["claude", "pi"]))
        self.assertEqual(run.call_count, 2)

    def test_an_unreachable_host(self) -> None:
        for outputs in ([(255, ""), (255, "")], [OSError("x"), subprocess.TimeoutExpired("ssh", 1)]):
            got, _ = self.run_probe(outputs)
            self.assertEqual((got["reachable"], got["vendors"], got["os"]), (False, [], "unknown"))

    def test_discovery_merges_configured_and_ssh_config_hosts_and_marks_what_is_in_the_config(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = pathlib.Path(td) / "config.json"
            cfg.write_text(json.dumps({"machines": {"local": "mine", "remotes": ["a", "bad host!", "mine"]}}))
            probed = []

            def fake(host, is_local=False):
                probed.append(host)
                return {"host": host, "isLocal": is_local, "reachable": True, "os": "x", "vendors": []}

            with mock.patch.object(server, "CONFIG_FILE", cfg), mock.patch.object(server, "_parse_ssh_config_hosts", return_value=["b", "mine"]), \
                    mock.patch.object(server, "_probe_host_vendors", side_effect=fake):
                out = server.discover_hosts_and_vendors()
        self.assertEqual(out["local"], "mine")
        self.assertEqual(out["configuredRemotes"], ["a", "mine"])
        self.assertEqual(probed[0], "mine", "the local machine is probed first")
        self.assertEqual(sorted(probed[1:]), ["a", "b"], "the local name is not probed again as a remote")
        by = {h["host"]: h["inConfig"] for h in out["hosts"]}
        self.assertEqual(by, {"mine": True, "a": True, "b": False})

    def test_discovery_survives_an_unreadable_config_and_no_remotes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = pathlib.Path(td) / "config.json"
            cfg.write_text("{nope")
            with mock.patch.object(server, "CONFIG_FILE", cfg), mock.patch.object(server, "_parse_ssh_config_hosts", return_value=[]), \
                    mock.patch.object(server.socket, "gethostname", return_value="solo"), mock.patch("sys.stderr"), \
                    mock.patch.object(server, "_probe_host_vendors", return_value={"host": "solo", "isLocal": True, "vendors": []}):
                out = server.discover_hosts_and_vendors()
        self.assertEqual((out["local"], [h["host"] for h in out["hosts"]]), ("solo", ["solo"]))


class TestRunCollect(unittest.TestCase):
    def run_script(self, body: str, extra_env: dict | None = None) -> dict:
        with tempfile.TemporaryDirectory() as td:
            fake = pathlib.Path(td) / "collect.py"
            fake.write_text(body)
            with mock.patch.object(server, "COLLECT_PY", fake), mock.patch.dict(os.environ, extra_env or {}), \
                    mock.patch.dict(server._state, {"running": True, "machines": [], "steps": {}, "progress": ""}):
                server._run_collect()
                return dict(server._state)

    def test_success_uses_the_done_line_and_ignores_ccusage_banners_for_progress(self) -> None:
        st = self.run_script("print('Using ccusage: x')\nprint('hello')\nprint('Done: 3 machines')\nprint('trailer')\n")
        self.assertEqual((st["running"], st["lastExitCode"], st["lastSummary"], st["lastError"]), (False, 0, "Done: 3 machines", ""))
        self.assertTrue(st["lastFinished"])

    def test_failure_keeps_the_tail_of_stderr(self) -> None:
        st = self.run_script("import sys\nprint('x')\nsys.stderr.write('E' * 900 + 'THE END')\nsys.exit(3)\n")
        self.assertEqual(st["lastExitCode"], 3)
        self.assertTrue(st["lastError"].endswith("THE END"))
        self.assertLessEqual(len(st["lastError"]), 500)

    def test_progress_lines_become_steps_and_stay_out_of_the_summary(self) -> None:
        st = self.run_script(
            "import os\nassert os.environ['TOKENTAB_PROGRESS'] == '1'\n"
            "print('@@tt {\"t\":\"plan\",\"machines\":[\"a\"]}')\nprint('@@tt {\"t\":\"step\",\"machine\":\"a\",\"step\":\"list\",\"status\":\"done\",\"detail\":\"ok\"}')\nprint('Done')\n")
        self.assertEqual(st["machines"], ["a"])
        self.assertEqual(st["steps"]["a"]["list"]["status"], "done")
        self.assertEqual(st["lastSummary"], "Done")

    def test_extra_path_is_put_in_front(self) -> None:
        st = self.run_script("import os\nprint('Done: ' + os.environ['PATH'].split(os.pathsep)[0])\n", {"EXTRA_PATH": "/opt/node/bin"})
        self.assertEqual(st["lastSummary"], "Done: /opt/node/bin")

    def test_a_collector_that_cannot_start_is_reported(self) -> None:
        with mock.patch.object(server.subprocess, "Popen", side_effect=OSError("no python")), \
                mock.patch.dict(server._state, {"running": True}):
            server._run_collect()
            st = dict(server._state)
        self.assertEqual((st["running"], st["lastExitCode"], st["lastError"]), (False, -1, "no python"))


class TestProgressEvents(unittest.TestCase):
    def test_malformed_and_foreign_events_are_swallowed_or_ignored(self) -> None:
        st: dict = {}
        self.assertFalse(server.apply_progress_event(st, "plain line"))
        for line in ("@@tt {nope", "@@tt [1]", '@@tt {"t":"plan","machines":"x"}', '@@tt {"t":"step"}',
                     '@@tt {"t":"step","machine":"m","step":"s","status":"weird"}'):
            self.assertTrue(server.apply_progress_event(st, line), line)
        self.assertEqual(st.get("steps", {}), {})

    def test_the_progress_headline_names_the_machine_but_not_the_write_step(self) -> None:
        st: dict = {}
        server.apply_progress_event(st, '@@tt {"t":"step","machine":"m","step":"fetch","status":"running","detail":"pulling"}')
        self.assertEqual(st["progress"], "m: pulling")
        server.apply_progress_event(st, '@@tt {"t":"step","machine":"*","step":"write","status":"running","detail":"Writing data.json"}')
        self.assertEqual(st["progress"], "Writing data.json")


class TestScheduler(unittest.TestCase):
    def test_it_sleeps_until_the_next_run_hour_then_refreshes(self) -> None:
        class Stop(Exception):
            pass

        with mock.patch.object(server.time, "sleep") as sleep, mock.patch.object(server, "_start_refresh", side_effect=Stop):
            with self.assertRaises(Stop):
                server._daily_scheduler(6)
        self.assertGreaterEqual(sleep.call_args[0][0], 1.0)
        self.assertLessEqual(sleep.call_args[0][0], 24 * 3600 + 1)


class TestMain(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dist = pathlib.Path(self._tmp.name) / "dist"
        self.dist.mkdir()
        for name, value in (("DIST", self.dist), ("DATA_FILE", pathlib.Path(self._tmp.name) / "data.json"), ("AUTH_PASSWORD", "")):
            p = mock.patch.object(server, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(server.DashboardHandler, "bind_host", "127.0.0.1")
        p.start()
        self.addCleanup(p.stop)

    def test_refuses_a_public_bind_without_a_password(self) -> None:
        with mock.patch.dict(os.environ, {"BIND_HOST": "0.0.0.0"}), self.assertRaises(SystemExit) as cm:
            server.main()
        self.assertIn("DASHBOARD_PASSWORD", str(cm.exception))

    def test_refuses_to_start_without_a_built_frontend(self) -> None:
        self.dist.rmdir()
        with mock.patch.dict(os.environ, {"BIND_HOST": "127.0.0.1"}), self.assertRaises(SystemExit) as cm:
            server.main()
        self.assertIn("not found", str(cm.exception))

    def test_serves_until_interrupted_and_schedules_refreshes_when_asked(self) -> None:
        fake_httpd = mock.MagicMock()
        fake_httpd.serve_forever.side_effect = KeyboardInterrupt
        env = {"BIND_HOST": "127.0.0.1", "PORT": "0", "REFRESH_HOUR": "6", "REFRESH_ON_START": "yes"}
        with mock.patch.dict(os.environ, env), mock.patch.object(server.http.server, "ThreadingHTTPServer", return_value=fake_httpd) as cls, \
                mock.patch.object(server.threading, "Thread") as thread, mock.patch.object(server, "_start_refresh") as refresh, \
                mock.patch("builtins.print"):
            server.main()
        cls.assert_called_once()
        fake_httpd.server_close.assert_called_once()
        refresh.assert_called_once()                      # no data.json yet
        self.assertEqual(thread.call_args[1]["args"], (6,))

    def test_an_existing_snapshot_is_not_refreshed_on_start_and_a_bad_hour_is_ignored(self) -> None:
        server.DATA_FILE.write_text("{}")
        fake_httpd = mock.MagicMock()
        fake_httpd.serve_forever.side_effect = KeyboardInterrupt
        env = {"BIND_HOST": "127.0.0.1", "PORT": "0", "REFRESH_HOUR": "99", "REFRESH_ON_START": "1"}
        with mock.patch.dict(os.environ, env), mock.patch.object(server.http.server, "ThreadingHTTPServer", return_value=fake_httpd), \
                mock.patch.object(server.threading, "Thread") as thread, mock.patch.object(server, "_start_refresh") as refresh, \
                mock.patch("builtins.print"):
            server.main()
        refresh.assert_not_called()
        thread.assert_not_called()


if __name__ == "__main__":
    unittest.main()
