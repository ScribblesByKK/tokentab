"""Edges of the remote transport: tar unpacking limits, pulls that fail, listing a host, git origins over ssh, ccusage."""
from __future__ import annotations

import errno
import io
import json
import os
import pathlib
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import collect  # noqa: E402
import fixtures  # noqa: E402

POSIX = os.name == "posix"


def make_tar(members: list[tuple[str, bytes | None, str]]) -> io.BytesIO:
    """members: (name, data, kind) with kind in file|dir|symlink|fifo."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, data, kind in members:
            ti = tarfile.TarInfo(name)
            ti.mtime = 1_700_000_000
            if kind == "dir":
                ti.type = tarfile.DIRTYPE
                tf.addfile(ti)
            elif kind == "symlink":
                ti.type = tarfile.SYMTYPE
                ti.linkname = "/etc/passwd"
                tf.addfile(ti)
            elif kind == "fifo":
                ti.type = tarfile.FIFOTYPE
                tf.addfile(ti)
            else:
                ti.size = len(data or b"")
                tf.addfile(ti, io.BytesIO(data or b""))
    buf.seek(0)
    return buf


class TestUnpackLimits(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dest = pathlib.Path(self._tmp.name) / "d"

    def test_not_a_tar_stream(self) -> None:
        with self.assertRaises(collect.PullError):
            collect.unpack_tar_stream(io.BytesIO(b"this is not a tar archive" * 100), self.dest)

    def test_too_many_files(self) -> None:
        tar = make_tar([(f"f{i}", b"x", "file") for i in range(3)])
        with self.assertRaisesRegex(collect.PullError, "too many files"):
            collect.unpack_tar_stream(tar, self.dest, max_files=2)

    def test_a_file_whose_header_already_exceeds_the_cap_is_refused_before_writing(self) -> None:
        tar = make_tar([("big", b"x" * 3_000_000, "file")])
        with self.assertRaisesRegex(collect.PullError, "larger than"):
            collect.unpack_tar_stream(tar, self.dest, max_bytes=2_000_000)
        self.assertFalse((self.dest / "big").exists())

    def test_a_stream_that_keeps_going_past_the_cap_is_cut(self) -> None:
        tar = make_tar([(f"f{i}", b"x" * 400_000, "file") for i in range(10)])
        with self.assertRaisesRegex(collect.PullError, "pull limit"):
            collect.unpack_tar_stream(tar, self.dest, max_bytes=1_500_000)

    def test_a_deadline_in_the_past_aborts(self) -> None:
        with self.assertRaisesRegex(collect.PullError, "timed out"):
            collect.unpack_tar_stream(make_tar([("a", b"x", "file")]), self.dest, timeout_s=-1)

    def test_links_special_files_secrets_appledouble_and_unsafe_names_are_not_written(self) -> None:
        tar = make_tar([
            ("ok/dir", None, "dir"), ("ok/file.jsonl", b"1", "file"), ("link", None, "symlink"), ("pipe", None, "fifo"),
            ("auth.json", b"s", "file"), (".ssh/id_rsa", b"k", "file"), ("._meta", b"x", "file"), ("../escape", b"x", "file"),
            ("/abs", b"x", "file"), ("a/../../b", b"x", "file"),
        ])
        written: dict[str, int] = {}
        stats = collect.unpack_tar_stream(tar, self.dest, written=written)
        self.assertEqual(sorted(p.relative_to(self.dest).as_posix() for p in self.dest.rglob("*") if p.is_file()), ["ok/file.jsonl"])
        self.assertEqual(written, {"ok/file.jsonl": 1})
        self.assertEqual((stats["skipped_links"], stats["skipped_secret"]), (2, 2))
        self.assertTrue((self.dest / "ok" / "dir").is_dir())
        self.assertFalse((self.dest.parent / "escape").exists())

    def test_the_host_mtime_is_kept_and_a_failure_to_set_it_is_harmless(self) -> None:
        tar = make_tar([("a", b"x", "file")])
        collect.unpack_tar_stream(tar, self.dest)
        self.assertEqual(int((self.dest / "a").stat().st_mtime), 1_700_000_000)
        with mock.patch.object(collect.os, "utime", side_effect=OSError("nope")):
            collect.unpack_tar_stream(make_tar([("b", b"y", "file")]), self.dest)
        self.assertEqual((self.dest / "b").read_bytes(), b"y")

    def test_a_full_disk_stops_the_pull_but_another_write_error_only_skips_the_file(self) -> None:
        real_replace = os.replace

        def full(src, dst):
            raise OSError(errno.ENOSPC, "no space")

        with mock.patch.object(collect.os, "replace", full), self.assertRaisesRegex(collect.PullError, "disk full"):
            collect.unpack_tar_stream(make_tar([("a", b"x", "file")]), self.dest)
        self.assertEqual(list(self.dest.rglob("*.part")), [], "the temp file is removed")

        def denied(src, dst):
            if str(dst).endswith("a"):
                raise PermissionError(errno.EACCES, "denied")
            return real_replace(src, dst)

        with mock.patch.object(collect.os, "replace", denied):
            stats = collect.unpack_tar_stream(make_tar([("a", b"x", "file"), ("b", b"y", "file")]), self.dest)
        self.assertEqual(stats["files"], 1)
        self.assertEqual((self.dest / "b").read_bytes(), b"y")

    def test_a_name_used_as_both_file_and_directory_keeps_the_first(self) -> None:
        stats = collect.unpack_tar_stream(make_tar([("x", b"file", "file"), ("x/inner", b"no", "file"), ("y/z", b"ok", "file")]), self.dest)
        self.assertEqual((self.dest / "x").read_bytes(), b"file")
        self.assertEqual((self.dest / "y" / "z").read_bytes(), b"ok")
        self.assertEqual(stats["files"], 2)

    def test_the_capped_reader_asks_for_a_sensible_chunk_when_told_to_read_everything(self) -> None:
        r = collect._CappedReader(io.BytesIO(b"abc"), 100, 1e18)
        self.assertEqual(r.read(-1), b"abc")
        self.assertEqual(r.read(0), b"")


@unittest.skipUnless(POSIX, "stands in for ssh/scp with sh")
class TestPulls(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = pathlib.Path(self._tmp.name)

    def ssh_as(self, shell_script: str):
        return mock.patch.object(collect, "ssh_argv", lambda h, t, c: ["sh", "-c", shell_script])

    def test_pull_tree_reports_a_remote_failure_and_a_garbled_stream(self) -> None:
        with self.ssh_as("exit 2"):
            ok, err, _ = collect.pull_tree("h", ".claude/projects", self.base / "d", False)
        self.assertEqual((ok, err), (False, "remote tar exited 2"))
        with self.ssh_as("echo definitely not tar"):
            ok, err, _ = collect.pull_tree("h", ".claude/projects", self.base / "d", False)
        self.assertFalse(ok)
        self.assertIn("tar", err.lower())

    def test_tar_exit_1_after_a_good_stream_is_fine(self) -> None:
        tar_path = self.base / "t.tar"
        tar_path.write_bytes(make_tar([("a", b"x", "file")]).getvalue())
        with self.ssh_as(f"cat {tar_path}; exit 1"):          # tar exits 1 when a log grew while it was being read
            ok, err, st = collect.pull_tree("h", "x", self.base / "d", False)
        self.assertTrue(ok, err)
        self.assertEqual(st["files"], 1)

    def test_pull_tree_enforces_the_byte_cap_it_is_given(self) -> None:
        tar_path = self.base / "t.tar"
        tar_path.write_bytes(make_tar([(f"f{i}", b"x" * 400_000, "file") for i in range(10)]).getvalue())
        with self.ssh_as(f"cat {tar_path}"):
            ok, err, _ = collect.pull_tree("h", "x", self.base / "d", False, max_bytes=1_500_000)
        self.assertFalse(ok)
        self.assertIn("pull limit", err)

    def test_pull_file_success_failure_timeout_and_size_cap(self) -> None:
        src = self.base / "src.db"
        src.write_bytes(b"data")
        dest = self.base / "out.db"
        with mock.patch.object(collect, "scp_argv", lambda h, t, rp, d, recursive=False: ["cp", str(src), d]):
            self.assertEqual(collect.pull_file("h", "x", dest), (True, "exit 0"))
        self.assertEqual(dest.read_bytes(), b"data")
        with mock.patch.object(collect, "scp_argv", lambda h, t, rp, d, recursive=False: ["sh", "-c", "echo 'boom: no such file' >&2; exit 1"]):
            ok, msg = collect.pull_file("h", "x", self.base / "n.db")
        self.assertEqual((ok, msg), (False, "boom: no such file"))
        with mock.patch.object(collect, "scp_argv", lambda h, t, rp, d, recursive=False: ["sleep", "5"]):
            self.assertEqual(collect.pull_file("h", "x", self.base / "t.db", timeout_s=0.3), (False, "timeout"))
        big = self.base / "big.db"
        with mock.patch.object(collect, "PULL_MAX_BYTES", 1000), mock.patch.object(
                collect, "scp_argv", lambda h, t, rp, d, recursive=False: ["sh", "-c", f"head -c 200000 /dev/zero > {big}; sleep 5"]):
            ok, msg = collect.pull_file("h", "x", big, timeout_s=10)
        self.assertFalse(ok)
        self.assertIn("pull limit", msg)
        self.assertFalse(big.exists())

    def test_pull_tail_refuses_a_stream_that_runs_past_the_cap(self) -> None:
        local = self.base / "log.jsonl"
        local.write_bytes(b"a" * 5000)
        remote = self.base / "remote.jsonl"
        remote.write_bytes(b"a" * 5000 + b"b" * 500_000)
        with mock.patch.object(collect, "ssh_argv", lambda h, t, c: ["cat", str(remote)]), self.assertRaises(collect.PullError):
            collect.pull_tail("h", "rel", "x", local, False, max_bytes=10_000)

    def test_pull_tail_notices_a_remote_file_that_is_shorter_than_ours(self) -> None:
        local = self.base / "log.jsonl"
        local.write_bytes(b"a" * 5000)
        with mock.patch.object(collect, "ssh_argv", lambda h, t, c: ["sh", "-c", "printf short"]), self.assertRaises(collect.TailMismatch):
            collect.pull_tail("h", "rel", "x", local, False)
        self.assertEqual(local.read_bytes(), b"a" * 5000, "our copy is untouched")

    def test_remote_commands_are_quoted_for_the_remote_shell(self) -> None:
        cmd = collect.remote_tail_command(".claude/projects", "it's a $(bad) name.jsonl", 10, windows=False)
        self.assertIn("tail -c +11 --", cmd)
        import shlex
        self.assertIn(shlex.quote(".claude/projects/it's a $(bad) name.jsonl"), cmd)
        win = collect.remote_tail_command(".claude/projects", "x'y.jsonl", 5, windows=True)
        self.assertIn("'.claude\\projects\\x''y.jsonl'", win)
        self.assertIn("Seek(5,", win)


class TestListRemote(unittest.TestCase):
    WIN_OUT = "D .claude/projects\r\n10 20 ./a.jsonl\r\nS 5 6 .hermes/state.db\r\n"

    def test_a_windows_host_answers_the_powershell_listing(self) -> None:
        with mock.patch.object(collect, "ssh_argv", lambda h, t, c: [sys.executable, "-c", f"import sys; sys.stdout.write({self.WIN_OUT!r})"]):
            reachable, listing, windows = collect.list_remote("h")
        self.assertEqual((reachable, windows), (True, True))
        self.assertEqual(listing["dirs"][".claude/projects"], {"a.jsonl": (10, 20)})
        self.assertEqual(listing["files"], {".hermes/state.db": (5, 6)})

    def test_a_windows_host_with_nothing_installed_is_reachable_and_empty(self) -> None:
        with mock.patch.object(collect, "ssh_argv", lambda h, t, c: [sys.executable, "-c", "pass"]):
            self.assertEqual(collect.list_remote("h"), (True, {"dirs": {}, "files": {}}, True))

    def test_an_unreachable_host_and_a_timeout(self) -> None:
        with mock.patch.object(collect, "ssh_argv", lambda h, t, c: [sys.executable, "-c", "import sys; sys.exit(255)"]):
            self.assertEqual(collect.list_remote("h"), (False, {"dirs": {}, "files": {}}, False))
        with mock.patch.object(collect.subprocess, "run", side_effect=subprocess.TimeoutExpired("ssh", 1)):
            self.assertEqual(collect.list_remote("h"), (False, {"dirs": {}, "files": {}}, False))
        with mock.patch.object(collect.subprocess, "run", side_effect=OSError("no ssh binary")):
            self.assertEqual(collect.list_remote("h"), (False, {"dirs": {}, "files": {}}, False))

    @unittest.skipUnless(POSIX, "uses sh")
    def test_a_unix_host_answers_the_posix_listing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = pathlib.Path(td)
            (home / ".claude" / "projects" / "p").mkdir(parents=True)
            (home / ".claude" / "projects" / "p" / "a.jsonl").write_bytes(b"12345")
            with mock.patch.dict(os.environ, {"HOME": str(home)}), mock.patch.object(collect, "ssh_argv", lambda h, t, c: ["sh", "-c", c]):
                reachable, listing, windows = collect.list_remote("h")
        self.assertEqual((reachable, windows), (True, False))
        self.assertEqual(listing["dirs"][".claude/projects"]["p/a.jsonl"][0], 5)


@unittest.skipUnless(POSIX, "stands in for ssh with sh and uses real git repositories")
class TestRemoteOrigins(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = pathlib.Path(self._tmp.name)
        self.repo = fixtures.init_repo(self.base / "repo one", "git@github.com:acme/api.git")   # a space and an origin
        self.bare = self.base / "no origin"
        self.bare.mkdir()
        subprocess.run(["git", "init", "-q", str(self.bare)], check=True)
        p = mock.patch.object(collect, "ORIGINS_CACHE_PATH", self.base / "o.json")
        p.start()
        self.addCleanup(p.stop)
        self.r = collect.OriginResolver("me", {})

    def test_a_unix_host_is_asked_over_ssh(self) -> None:
        paths = {str(self.repo), str(self.bare), str(self.base / "missing")}
        with mock.patch.object(collect, "ssh_argv", lambda h, t, c: ["sh", "-c", c]):
            self.assertTrue(self.r._resolve_remote_batch("far", paths))
        self.assertEqual(self.r.cache[self.r._key("far", str(self.repo))], "git@github.com:acme/api.git")
        self.assertIsNone(self.r.cache[self.r._key("far", str(self.bare))])
        self.assertNotIn(self.r._key("far", str(self.base / "missing")), self.r.cache)
        self.assertTrue(self.r.common_dirs[self.r._key("far", str(self.repo))].endswith("/.git"))

    def test_paths_with_quotes_cannot_break_out_of_the_remote_command(self) -> None:
        evil = self.base / "x'; touch pwned; echo '"
        evil.mkdir()
        with mock.patch.object(collect, "ssh_argv", lambda h, t, c: ["sh", "-c", c]):
            self.r._resolve_remote_batch("far", {str(evil)})
        self.assertFalse((pathlib.Path.cwd() / "pwned").exists())
        self.assertFalse((self.base / "pwned").exists())

    def test_a_windows_host_answers_in_orig_lines(self) -> None:
        out = "ORIG:C:\\w\\api|https://github.com/acme/api.git|C:/w/api/.git\nORIG:C:\\w\\none||\nnoise\nORIG:short\n"
        with mock.patch.object(collect, "ssh_argv", lambda h, t, c: [sys.executable, "-c", f"import sys; sys.stdout.write({out!r})"]):
            self.assertTrue(self.r._resolve_remote_batch("win", {"C:\\w\\api", "C:\\w\\none"}))
        self.assertEqual(self.r.cache[self.r._key("win", "C:\\w\\api")], "https://github.com/acme/api.git")
        self.assertEqual(self.r.common_dirs[self.r._key("win", "C:\\w\\api")], "C:/w/api/.git")
        self.assertIsNone(self.r.cache[self.r._key("win", "C:\\w\\none")])

    def test_an_unreachable_host_is_reported_as_unanswered(self) -> None:
        with mock.patch.object(collect, "ssh_argv", lambda h, t, c: [sys.executable, "-c", "import sys; sys.exit(255)"]):
            self.assertFalse(self.r._resolve_remote_batch("far", {"/x"}))
        with mock.patch.object(collect.subprocess, "run", side_effect=subprocess.TimeoutExpired("ssh", 1)):
            self.assertFalse(self.r._resolve_remote_batch("far", {"/x"}))
        self.assertTrue(self.r._resolve_remote_batch("far", set()))

    def test_local_paths_walk_up_from_deleted_directories_and_skip_the_root(self) -> None:
        gone = self.repo / ".claude" / "worktrees" / "deleted"
        self.r._resolve_local_batch({str(gone), "/definitely/not/here/at/all", "", "   "})
        self.assertEqual(self.r.cache[self.r._key("me", str(gone))], "git@github.com:acme/api.git")
        self.assertIsNone(self.r.cache[self.r._key("me", "/definitely/not/here/at/all")])
        with mock.patch.object(collect.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 5)):
            self.r._resolve_local_batch({str(self.bare)})   # a hung git must not stop the run


class TestCcusage(unittest.TestCase):
    def test_finding_the_binary(self) -> None:
        with mock.patch.object(collect.shutil, "which", return_value="/usr/bin/ccusage"):
            self.assertEqual(collect.resolve_ccusage_bin(), ["/usr/bin/ccusage"])
        with tempfile.TemporaryDirectory() as td, mock.patch.object(collect.shutil, "which", return_value=None), \
                mock.patch.object(pathlib.Path, "home", return_value=pathlib.Path(td)):
            old = pathlib.Path(td) / ".npm/_npx/aaa/node_modules/@ccusage/ccusage-linux-x64/bin/ccusage"
            new = pathlib.Path(td) / ".npm/_npx/bbb/node_modules/@ccusage/ccusage-linux-x64/bin/ccusage"
            for p, t in ((old, 1_000), (new, 2_000)):
                p.parent.mkdir(parents=True)
                p.write_text("#!/bin/sh\n")
                p.chmod(0o755)
                os.utime(p, (t, t))
            self.assertEqual(collect.resolve_ccusage_bin(), [str(new)], "the most recently installed one")

    def test_when_nothing_is_installed_it_warms_npx_and_falls_back_to_it(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.object(collect.shutil, "which", return_value=None), \
                mock.patch.object(pathlib.Path, "home", return_value=pathlib.Path(td)), \
                mock.patch.object(collect.subprocess, "run") as run:
            self.assertEqual(collect.resolve_ccusage_bin(), ["npx", "-y", f"ccusage@{collect.CCUSAGE_VERSION}"])
            self.assertIn(f"ccusage@{collect.CCUSAGE_VERSION}", run.call_args[0][0])

    def test_when_warming_npx_installs_it_the_installed_binary_is_used(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.object(collect.shutil, "which", return_value=None), \
                mock.patch.object(pathlib.Path, "home", return_value=pathlib.Path(td)):
            exe = pathlib.Path(td) / ".npm/_npx/ccc/node_modules/@ccusage/ccusage-linux-x64/bin/ccusage"

            def install(*a, **k):
                exe.parent.mkdir(parents=True)
                exe.write_text("#!/bin/sh\n")
                exe.chmod(0o755)

            with mock.patch.object(collect.subprocess, "run", side_effect=install):
                self.assertEqual(collect.resolve_ccusage_bin(), [str(exe)])

    @unittest.skipUnless(POSIX, "uses sh as the stand-in binary")
    def test_run_ccusage_parses_json_sets_home_and_survives_junk(self) -> None:
        env_dump = ["sh", "-c", 'printf \'{"home":"%s","telemetry":"%s","args":"%s"}\' "$HOME" "$CCUSAGE_TELEMETRY_DISABLED" "$*"', "cc"]
        out = collect.run_ccusage(env_dump, ["daily", "--json"], fake_home=pathlib.Path("/tmp/fake-home"))
        self.assertEqual(out, {"home": "/tmp/fake-home", "telemetry": "1", "args": "daily --json"})
        self.assertEqual(collect.run_ccusage(["sh", "-c", "true", "cc"], []), {})
        with mock.patch("sys.stderr"):
            self.assertEqual(collect.run_ccusage(["sh", "-c", "echo not json", "cc"], []), {})
            self.assertEqual(collect.run_ccusage(["/definitely/not/a/binary"], []), {})


if __name__ == "__main__":
    unittest.main()
