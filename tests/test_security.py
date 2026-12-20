"""Security guards: host-name validation, ssh/scp argv, PowerShell quoting, Host/Origin/password checks."""
from __future__ import annotations

import base64
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import collect  # noqa: E402
import server  # noqa: E402


class TestHostValidation(unittest.TestCase):
    def test_accepts_aliases_and_dns_names(self) -> None:
        for h in ("box", "my-laptop", "mac_mini", "host.example.com", "100.64.0.1", "a1"):
            self.assertTrue(collect.valid_host(h), h)

    def test_rejects_option_injection_traversal_and_junk(self) -> None:
        for h in ("-oProxyCommand=touch /tmp/x", "-v", "../etc", "a/../b", "a/b", "", " box", "box ", "bo x", "box;ls",
                  "user@box", "a" * 300, None, 5):
            self.assertFalse(collect.valid_host(h), repr(h))

    def test_argv_separates_host_from_options(self) -> None:
        argv = collect.ssh_argv("box", 7, "echo hi")
        self.assertEqual(argv[-3:], ["--", "box", "echo hi"])
        self.assertIn("ForwardAgent=no", argv)
        self.assertIn("ClearAllForwardings=yes", argv)
        self.assertEqual(collect.scp_argv("box", 7, ".claude/projects/.", "/tmp/d", recursive=True)[-3:],
                         ["--", "box:.claude/projects/.", "/tmp/d"])
        with self.assertRaises(ValueError):
            collect.ssh_argv("-oProxyCommand=x", 5, "id")
        with self.assertRaises(ValueError):
            collect.scp_argv("../x", 5, "a", "b")

    def test_invalid_host_never_touches_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            old = collect.CACHE
            collect.CACHE = pathlib.Path(td) / "cache"
            try:
                root, fresh, note, warnings = collect.sync_remote_host("../../escape")
            finally:
                collect.CACHE = old
            self.assertIsNone(root)
            self.assertFalse(fresh)
            self.assertEqual(note, "invalid host name")
            self.assertTrue(warnings)
            self.assertFalse((pathlib.Path(td) / "cache").exists())


class TestPowerShellQuote(unittest.TestCase):
    def test_doubles_ascii_and_typographic_quotes(self) -> None:
        self.assertEqual(collect.ps_quote("a'b"), "'a''b'")
        self.assertEqual(collect.ps_quote("a\u2019; calc; \u2018"), "'a\u2019\u2019; calc; \u2018\u2018'")
        self.assertEqual(collect.ps_quote("C:\\Users\\me"), "'C:\\Users\\me'")


class TestRequestChecks(unittest.TestCase):
    def test_host_allowlist_blocks_dns_rebinding(self) -> None:
        self.assertTrue(server.host_allowed("localhost:8791", "127.0.0.1"))
        self.assertTrue(server.host_allowed("127.0.0.1:8791", "127.0.0.1"))
        self.assertTrue(server.host_allowed("[::1]:8791", "127.0.0.1"))
        self.assertFalse(server.host_allowed("evil.example:8791", "127.0.0.1"))
        self.assertFalse(server.host_allowed("127.0.0.1.evil.example", "127.0.0.1"))
        self.assertFalse(server.host_allowed(None, "127.0.0.1"))

    def test_non_loopback_bind_allows_its_own_address_only(self) -> None:
        self.assertTrue(server.host_allowed("192.168.1.5:8791", "192.168.1.5"))
        self.assertFalse(server.host_allowed("192.168.1.6:8791", "192.168.1.5"))

    def test_origin_must_match_host(self) -> None:
        self.assertTrue(server.origin_allowed(None, "localhost:8791"))
        self.assertTrue(server.origin_allowed("http://localhost:8791", "localhost:8791"))
        self.assertFalse(server.origin_allowed("https://evil.example", "localhost:8791"))
        self.assertFalse(server.origin_allowed("null", "localhost:8791"))

    def test_password(self) -> None:
        good = "Basic " + base64.b64encode(b"anyone:s3cret").decode()
        bad = "Basic " + base64.b64encode(b"anyone:nope").decode()
        self.assertTrue(server.password_ok(None, ""))
        self.assertTrue(server.password_ok(good, "s3cret"))
        self.assertFalse(server.password_ok(bad, "s3cret"))
        self.assertFalse(server.password_ok(None, "s3cret"))
        self.assertFalse(server.password_ok("Bearer s3cret", "s3cret"))
        self.assertFalse(server.password_ok("Basic !!!notbase64", "s3cret"))


class TestLiveServer(unittest.TestCase):
    """Starts server.py for real on a free port and sends it hostile requests."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        tdir = pathlib.Path(cls.tmp.name)
        (tdir / "dist").mkdir()
        (tdir / "dist" / "index.html").write_text("<!doctype html><title>t</title>")
        (tdir / "dist" / "sub").mkdir()
        (tdir / "dist" / "sub" / "x.txt").write_text("x")
        # server.py resolves dist/ next to itself, so run a copy of the modules beside our fake dist.
        for name in ("server.py", "collect.py", "usage_index.py"):
            (tdir / name).write_text((ROOT / name).read_text())
        import socket
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        env = dict(os.environ, PORT=str(cls.port), BIND_HOST="127.0.0.1", CONFIG_PATH=str(tdir / "none.json"),
                   DIST_DATA_PATH=str(tdir / "data.json"), CACHE_DIR=str(tdir / "cache"))
        env.pop("DASHBOARD_PASSWORD", None)
        cls.proc = subprocess.Popen([sys.executable, str(tdir / "server.py")], cwd=str(tdir), env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/", timeout=1)
                break
            except Exception:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.proc.terminate()
        cls.proc.wait(timeout=5)
        cls.tmp.cleanup()

    def req(self, path: str = "/", method: str = "GET", headers: dict | None = None, body: bytes | None = None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, data=body, headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_normal_page_has_security_headers(self) -> None:
        code, headers, _ = self.req("/")
        self.assertEqual(code, 200)
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["X-Frame-Options"], "DENY")

    def test_rebinding_host_is_refused(self) -> None:
        for path in ("/", "/api/status", "/data.json", "/api/discover"):
            code, _, _ = self.req(path, headers={"Host": "evil.example"})
            self.assertEqual(code, 403, path)

    def test_cross_origin_post_is_refused(self) -> None:
        for method, path in (("POST", "/api/refresh"), ("POST", "/api/overrides"), ("DELETE", "/api/overrides")):
            code, _, _ = self.req(path, method=method, headers={"Origin": "https://evil.example"}, body=b"{}" if method == "POST" else None)
            self.assertEqual(code, 403, path)
        code, _, _ = self.req("/api/refresh", method="POST", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(code, 403)

    def test_same_origin_post_still_works(self) -> None:
        code, _, _ = self.req("/api/overrides", method="POST",
                              headers={"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"},
                              body=b'{"vendorOverrides":{},"modelRates":{}}')
        self.assertEqual(code, 200)

    def test_no_directory_listing_and_no_traversal(self) -> None:
        self.assertEqual(self.req("/sub/")[0], 404)
        self.assertEqual(self.req("/../server.py")[0], 404)
        self.assertEqual(self.req("/%2e%2e/server.py")[0], 404)
        self.assertEqual(self.req("/sub/x.txt")[0], 200)

    def test_refuses_to_bind_publicly_without_password(self) -> None:
        env = dict(os.environ, BIND_HOST="0.0.0.0", PORT="0")
        env.pop("DASHBOARD_PASSWORD", None)
        r = subprocess.run([sys.executable, str(ROOT / "server.py")], env=env, capture_output=True, text=True, timeout=15)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("DASHBOARD_PASSWORD", r.stderr)


class TestImageContents(unittest.TestCase):
    """The Docker build copies public/ (icons) but must never carry the user's real data.json into the image."""

    def test_public_is_copied_but_real_data_is_excluded(self) -> None:
        dockerfile = (ROOT / "Dockerfile").read_text()
        ignore = {ln.strip() for ln in (ROOT / ".dockerignore").read_text().splitlines()}
        self.assertIn("COPY public ./public", dockerfile)
        self.assertIn("public/data.json", ignore)
        for name in ("config.json", "cache", "data"):
            self.assertTrue(name in ignore or name == "config.json", name)   # config.json is replaced by the example in the image

    def test_every_python_module_the_server_imports_is_copied(self) -> None:
        dockerfile = (ROOT / "Dockerfile").read_text()
        for mod in ("collect.py", "usage_index.py", "server.py"):
            self.assertIn(mod, dockerfile)


if __name__ == "__main__":
    unittest.main()


# ---- Safe remote pull ---------------------------------------------------------------------------------------------
import io  # noqa: E402
import tarfile  # noqa: E402


def _tar(members: list[tuple[str, dict]]) -> io.BytesIO:
    """Build a tar archive. Each member is (name, {type, data, linkname})."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, spec in members:
            info = tarfile.TarInfo(name)
            typ = spec.get("type", "file")
            data = spec.get("data", b"")
            if typ == "file":
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
            elif typ == "dir":
                info.type = tarfile.DIRTYPE
                tf.addfile(info)
            elif typ == "symlink":
                info.type = tarfile.SYMTYPE
                info.linkname = spec["linkname"]
                tf.addfile(info)
            elif typ == "hardlink":
                info.type = tarfile.LNKTYPE
                info.linkname = spec["linkname"]
                tf.addfile(info)
            elif typ == "fifo":
                info.type = tarfile.FIFOTYPE
                tf.addfile(info)
            elif typ == "chr":
                info.type = tarfile.CHRTYPE
                tf.addfile(info)
    buf.seek(0)
    return buf


class TestSafeUnpack(unittest.TestCase):
    def unpack(self, members, **kw):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        dest = pathlib.Path(td.name) / "out"
        stats = collect.unpack_tar_stream(_tar(members), dest, **kw)
        return dest, stats, pathlib.Path(td.name)

    def files(self, dest: pathlib.Path) -> set[str]:
        return {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file() or p.is_symlink()}

    def test_regular_files_and_dirs_are_extracted(self) -> None:
        dest, stats, _ = self.unpack([("./", {"type": "dir"}), ("./proj/", {"type": "dir"}),
                                      ("./proj/a.jsonl", {"data": b'{"a":1}\n'}), ("b.jsonl", {"data": b"x"})])
        self.assertEqual(self.files(dest), {"proj/a.jsonl", "b.jsonl"})
        self.assertEqual(stats["files"], 2)
        self.assertEqual((dest / "proj" / "a.jsonl").read_bytes(), b'{"a":1}\n')

    def test_symlinks_hardlinks_and_special_files_are_never_created(self) -> None:
        dest, stats, tmp = self.unpack([
            ("loop", {"type": "symlink", "linkname": "."}),
            ("etc", {"type": "symlink", "linkname": "../../../../etc"}),
            ("key", {"type": "symlink", "linkname": "/home/u/.ssh/id_ed25519"}),
            ("hard", {"type": "hardlink", "linkname": "ok.txt"}),
            ("fifo", {"type": "fifo"}), ("dev", {"type": "chr"}),
            ("ok.txt", {"data": b"1"}),
        ])
        self.assertEqual(self.files(dest), {"ok.txt"})
        self.assertEqual(stats["skipped_links"], 6)
        self.assertEqual([p for p in dest.rglob("*") if p.is_symlink()], [])

    def test_absolute_and_dotdot_names_cannot_escape(self) -> None:
        dest, _, tmp = self.unpack([
            ("/tmp/pwned-abs", {"data": b"x"}), ("../pwned-up", {"data": b"x"}), ("a/../../pwned-up2", {"data": b"x"}),
            ("C:/Windows/pwned", {"data": b"x"}), ("a//b", {"data": b"x"}), ("fine/ok.txt", {"data": b"1"}),
        ])
        self.assertEqual(self.files(dest), {"fine/ok.txt"})
        self.assertEqual({p.name for p in tmp.iterdir()}, {"out"})

    def test_credential_like_files_are_dropped(self) -> None:
        dest, stats, _ = self.unpack([
            ("auth.json", {"data": b"{}"}), ("oauth_creds.json", {"data": b"{}"}), ("x/credentials.json", {"data": b"{}"}),
            (".ssh/id_ed25519", {"data": b"k"}), ("id_rsa", {"data": b"k"}), ("api_token.txt", {"data": b"t"}),
            ("server.pem", {"data": b"p"}), (".env", {"data": b"e"}), ("sessions/s1.jsonl", {"data": b"{}"}),
        ])
        self.assertEqual(self.files(dest), {"sessions/s1.jsonl"})
        self.assertEqual(stats["skipped_secret"], 8)

    def test_macos_appledouble_files_are_skipped_silently(self) -> None:
        dest, stats, _ = self.unpack([("._.", {"data": b"x"}), ("proj/._a.jsonl", {"data": b"x"}), ("proj/a.jsonl", {"data": b"1"})])
        self.assertEqual(self.files(dest), {"proj/a.jsonl"})
        self.assertEqual(stats["skipped_links"], 0)

    def test_byte_cap_aborts_the_stream(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(collect.PullError):
                collect.unpack_tar_stream(_tar([("big.bin", {"data": b"\0" * 5_000_000})]), pathlib.Path(td) / "o", max_bytes=1_000_000)

    def test_file_count_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(collect.PullError):
                collect.unpack_tar_stream(_tar([(f"f{i}", {"data": b"x"}) for i in range(10)]), pathlib.Path(td) / "o", max_files=5)

    def test_deadline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(collect.PullError):
                collect.unpack_tar_stream(_tar([("a", {"data": b"x"})]), pathlib.Path(td) / "o", timeout_s=-1)

    def test_file_dir_name_conflict_keeps_first(self) -> None:
        dest, _, _ = self.unpack([("a", {"data": b"file"}), ("a/b.txt", {"data": b"x"}), ("c/d", {"data": b"1"}), ("c", {"data": b"2"})])
        self.assertEqual(self.files(dest), {"a", "c/d"})

    def test_garbage_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(collect.PullError):
                collect.unpack_tar_stream(io.BytesIO(b"this is not a tar archive" * 100), pathlib.Path(td) / "o")

    def test_remote_commands_quote_paths_and_target_the_right_shell(self) -> None:
        self.assertEqual(collect.remote_tar_command("Library/Application Support/goose/sessions", False),
                         'COPYFILE_DISABLE=1 tar -C "$HOME/Library/Application Support/goose/sessions" -cf - . 2>/dev/null')
        self.assertEqual(collect.remote_tar_command(".claude/projects", True),
                         'tar -C "$env:USERPROFILE\\.claude\\projects" -cf - .')
