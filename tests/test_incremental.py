"""Incremental pull: only changed files travel, big logs are extended by their tail, nothing the host deletes is lost.

The "remote" is this machine: ssh is replaced by `sh -c`, with HOME pointing at a throw-away directory, so the real
listing / tar / tail commands (GNU or BSD flavour, depending on the OS running the tests) are exercised."""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import collect  # noqa: E402

POSIX = os.name == "posix"
REL = ".claude/projects"


class TestPlanning(unittest.TestCase):
    def test_skips_unchanged_extends_big_jsonl_and_refetches_the_rest(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            big = collect.TAIL_MIN_SIZE + 10

            def put(name: str, size: int) -> None:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_bytes(b"x" * size)

            put("same.jsonl", 10)
            put("grown.jsonl", big)
            put("small-grown.jsonl", 10)
            put("rewritten.jsonl", big)
            put("notlog.txt", big)
            held = {"same.jsonl": [10, 5], "grown.jsonl": [big, 5], "small-grown.jsonl": [10, 5],
                    "rewritten.jsonl": [big, 5], "notlog.txt": [big, 5], "gone-locally.jsonl": [10, 5]}
            listing = {
                "same.jsonl": (10, 5),
                "grown.jsonl": (big + 500, 9),
                "small-grown.jsonl": (50, 9),
                "rewritten.jsonl": (big - 3, 9),   # shrank: cannot be an append
                "notlog.txt": (big + 5, 9),
                "gone-locally.jsonl": (10, 5),      # recorded, but the file is no longer on our disk
                "brand-new.jsonl": (7, 1),
            }
            whole, tails = collect.plan_dir_sync(listing, held, root)
            self.assertEqual(tails, ["grown.jsonl"])
            self.assertEqual(sorted(whole), ["brand-new.jsonl", "gone-locally.jsonl", "notlog.txt", "rewritten.jsonl",
                                             "small-grown.jsonl"])

    def test_a_local_file_that_differs_from_our_record_is_refetched(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            (root / "a.jsonl").write_bytes(b"x" * 99)  # record says 10 bytes: something else touched it
            whole, tails = collect.plan_dir_sync({"a.jsonl": (10, 5)}, {"a.jsonl": [10, 5]}, root)
            self.assertEqual((whole, tails), (["a.jsonl"], []))


class TestListingParser(unittest.TestCase):
    def test_parses_dirs_files_and_drops_unsafe_names(self) -> None:
        text = "\n".join([
            "D .claude/projects",
            "12 100 ./a/b.jsonl",
            "7 100 ./name with spaces.jsonl",
            "5 100 ./../escape.jsonl",
            "5 100 ./auth.json",
            "5 100 ./._appledouble",
            "5 100 ./.ssh/id_rsa",
            "not a line",
            "D .codex/sessions",
            "S 99 200 .hermes/state.db",
            "S x y bad",
        ])
        listing = collect.parse_listing(text)
        self.assertEqual(listing["dirs"][".claude/projects"],
                         {"a/b.jsonl": (12, 100), "name with spaces.jsonl": (7, 100)})
        self.assertEqual(listing["dirs"][".codex/sessions"], {})
        self.assertEqual(listing["files"], {".hermes/state.db": (99, 200)})

    def test_tolerates_windows_line_endings(self) -> None:
        listing = collect.parse_listing("D .claude/projects\r\n3 4 ./x.jsonl\r\n")
        self.assertEqual(listing["dirs"][".claude/projects"], {"x.jsonl": (3, 4)})


@unittest.skipUnless(POSIX, "the fake remote runs commands through sh")
class TestIncrementalPull(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self._tmp.name)
        self.remote_home = base / "remote-home"
        self.cache = base / "cache"
        (self.remote_home / REL).mkdir(parents=True)
        self.commands: list[str] = []

        def fake_ssh(host: str, timeout: int, remote_cmd: str) -> list[str]:
            self.commands.append(remote_cmd)
            return ["sh", "-c", remote_cmd]

        patches = [
            mock.patch.dict(os.environ, {"HOME": str(self.remote_home)}),
            mock.patch.object(collect, "CACHE", self.cache),
            mock.patch.object(collect, "ssh_argv", fake_ssh),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._tmp.cleanup)

    def write(self, rel: str, data: bytes, mtime: int | None = None) -> pathlib.Path:
        p = self.remote_home / REL / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        if mtime is not None:
            os.utime(p, (mtime, mtime))
        return p

    def cached(self, rel: str) -> pathlib.Path:
        return self.cache / "box" / REL / rel

    def sync(self) -> list[str]:
        self.commands.clear()
        root, fresh, note, warnings = collect.sync_remote_host("box")
        self.assertEqual((fresh, note), (True, "ok"), warnings)
        return warnings

    def tar_calls(self) -> list[str]:
        return [c for c in self.commands if " tar " in " " + c or c.startswith("tar ") or "tar -C" in c]

    def test_second_sync_transfers_nothing(self) -> None:
        self.write("p1/a.jsonl", b'{"a":1}\n')
        self.write("p1/b.jsonl", b'{"b":2}\n')
        self.assertEqual(self.sync(), [])
        self.assertEqual(self.cached("p1/a.jsonl").read_bytes(), b'{"a":1}\n')
        self.assertTrue(self.tar_calls(), "first sync must pull")
        self.assertEqual(self.sync(), [])
        self.assertEqual(self.tar_calls(), [], "nothing changed, so nothing should be pulled")
        self.assertFalse([c for c in self.commands if "tail -c" in c])

    def test_only_changed_and_new_files_are_requested(self) -> None:
        self.write("p/a.jsonl", b"one\n", mtime=1_700_000_000)
        self.write("p/b.jsonl", b"two\n", mtime=1_700_000_000)
        self.sync()
        self.write("p/b.jsonl", b"two changed\n", mtime=1_700_000_100)
        self.write("p/c.jsonl", b"three\n", mtime=1_700_000_100)
        self.sync()
        calls = self.tar_calls()
        self.assertEqual(len(calls), 1)
        self.assertIn("-T -", calls[0])
        self.assertEqual(self.cached("p/b.jsonl").read_bytes(), b"two changed\n")
        self.assertEqual(self.cached("p/c.jsonl").read_bytes(), b"three\n")
        self.assertEqual(self.cached("p/a.jsonl").read_bytes(), b"one\n")

    def test_big_log_that_only_grew_is_extended_not_recopied(self) -> None:
        base = (b'{"line":"' + b"x" * 200 + b'"}\n') * 2000          # ~400 KB: above the tail threshold
        self.write("p/big.jsonl", base, mtime=1_700_000_000)
        self.sync()
        self.assertEqual(self.cached("p/big.jsonl").read_bytes(), base)
        more = b'{"line":"appended"}\n' * 50
        self.write("p/big.jsonl", base + more, mtime=1_700_000_100)
        self.sync()
        self.assertEqual(self.cached("p/big.jsonl").read_bytes(), base + more)
        self.assertEqual(len([c for c in self.commands if "tail -c" in c]), 1)
        self.assertEqual(self.tar_calls(), [])
        self.sync()                                                  # and now it is up to date again
        self.assertEqual(self.commands and [c for c in self.commands if "tail -c" in c], [])

    def test_a_rewritten_log_falls_back_to_a_whole_copy(self) -> None:
        base = (b'{"line":"' + b"x" * 200 + b'"}\n') * 2000
        self.write("p/big.jsonl", base, mtime=1_700_000_000)
        self.sync()
        rewritten = base.replace(b"xxxxx", b"yyyyy") + b'{"line":"tail"}\n' * 40   # same prefix length, different bytes
        self.write("p/big.jsonl", rewritten, mtime=1_700_000_100)
        self.sync()
        self.assertEqual(self.cached("p/big.jsonl").read_bytes(), rewritten)

    def test_what_the_host_deletes_stays_in_the_archive(self) -> None:
        p = self.write("old/session.jsonl", b"history\n")
        self.sync()
        p.unlink()
        self.write("new/session.jsonl", b"fresh\n")
        self.sync()
        self.assertEqual(self.cached("old/session.jsonl").read_bytes(), b"history\n")
        self.assertEqual(self.cached("new/session.jsonl").read_bytes(), b"fresh\n")

    def test_credentials_and_symlinks_never_travel(self) -> None:
        self.write("p/ok.jsonl", b"fine\n")
        self.write("p/auth.json", b'{"token":"s3cret"}')
        secret_dir = self.remote_home / "elsewhere"
        secret_dir.mkdir()
        (secret_dir / "leak.jsonl").write_bytes(b"leaked\n")
        (self.remote_home / REL / "link").symlink_to(secret_dir)
        (self.remote_home / REL / "p" / "alias.jsonl").symlink_to(secret_dir / "leak.jsonl")
        self.sync()
        self.assertTrue(self.cached("p/ok.jsonl").exists())
        self.assertFalse(self.cached("p/auth.json").exists())
        self.assertFalse(self.cached("link").exists())
        self.assertFalse(self.cached("p/alias.jsonl").exists())
        found = [p.name for p in (self.cache / "box").rglob("*") if p.is_file()]
        self.assertNotIn("leak.jsonl", found)

    def test_many_changes_use_one_whole_directory_stream(self) -> None:
        for i in range(collect.TREE_PULL_MIN_FILES + 5):
            self.write(f"p/f{i}.jsonl", b"x\n")
        self.sync()
        calls = self.tar_calls()
        self.assertEqual(len(calls), 1)
        self.assertNotIn("-T -", calls[0])
        self.assertEqual(len(list((self.cache / "box" / REL / "p").glob("*.jsonl"))), collect.TREE_PULL_MIN_FILES + 5)

    def test_unreachable_host_uses_the_cached_copy(self) -> None:
        self.write("p/a.jsonl", b"one\n")
        self.sync()
        with mock.patch.object(collect, "ssh_argv", lambda *_a, **_k: ["sh", "-c", "exit 255"]):
            root, fresh, note, warnings = collect.sync_remote_host("box")
        self.assertEqual((fresh, note), (False, "unreachable, using cached copy"))
        self.assertEqual(self.cached("p/a.jsonl").read_bytes(), b"one\n")


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(os.name == "nt", "runs the PowerShell listing script")
class TestWindowsListing(unittest.TestCase):
    def test_powershell_listing_matches_the_parser_and_skips_junctions(self) -> None:
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            home = pathlib.Path(td) / "home"
            proj = home / ".claude" / "projects" / "proj one"
            proj.mkdir(parents=True)
            (proj / "a b.jsonl").write_bytes(b"12345")
            (proj / "auth.json").write_bytes(b"secret")
            outside = pathlib.Path(td) / "outside"
            outside.mkdir()
            (outside / "leak.jsonl").write_bytes(b"leak")
            subprocess.run(["cmd", "/c", "mklink", "/J", str(home / ".claude" / "projects" / "junction"), str(outside)],
                           check=True, capture_output=True)
            (home / ".hermes").mkdir()
            (home / ".hermes" / "state.db").write_bytes(b"db")
            dirs = [".claude/projects", ".codex/sessions"]
            files = [".hermes/state.db", ".hermes/state.db-wal"]
            script = collect._powershell_listing_script(dirs, files)
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                               text=True, encoding="utf-8", env=dict(os.environ, USERPROFILE=str(home)), timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            listing = collect.parse_listing(r.stdout)
            self.assertEqual(list(listing["dirs"]), [".claude/projects"])
            got = listing["dirs"][".claude/projects"]
            self.assertEqual(list(got), ["proj one/a b.jsonl"])
            self.assertEqual(got["proj one/a b.jsonl"][0], 5)
            self.assertEqual(listing["files"][".hermes/state.db"][0], 2)
            self.assertNotIn(".hermes/state.db-wal", listing["files"])
