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


class FakeRemoteBase(unittest.TestCase):
    __test__ = False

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

        def fake_scp(host: str, timeout: int, remote_path: str, dest: str, recursive: bool = False) -> list[str]:
            self.commands.append("scp " + remote_path)
            return ["cp", str(self.remote_home / remote_path), dest]

        patches = [
            mock.patch.dict(os.environ, {"HOME": str(self.remote_home)}),
            mock.patch.object(collect, "CACHE", self.cache),
            mock.patch.object(collect, "ssh_argv", fake_ssh),
            mock.patch.object(collect, "scp_argv", fake_scp),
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



@unittest.skipUnless(POSIX, "the fake remote runs commands through sh")
class TestIncrementalPull(FakeRemoteBase):
    __test__ = True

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


@unittest.skipUnless(POSIX, "the fake remote runs commands through sh")
class TestIncrementalGrill(FakeRemoteBase):
    __test__ = True

    def snapshot_remote(self) -> dict[str, bytes]:
        root = self.remote_home / REL
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file() and not p.is_symlink()}

    def local_tree(self) -> dict[str, bytes]:
        root = self.cache / "box" / REL
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()} if root.exists() else {}

    def test_random_histories_end_up_with_exactly_the_remote_content_and_keep_what_was_deleted(self) -> None:
        import random
        names = ["a.jsonl", "b c.jsonl", "ünï.jsonl", "-dash.jsonl", "deep/x.jsonl", "deep/er/y.jsonl", "plain.txt"]
        for seed in range(6):
            with self.subTest(seed=seed):
                rnd = random.Random(seed)
                shutil_rmtree(self.remote_home / REL)
                shutil_rmtree(self.cache)
                (self.remote_home / REL).mkdir(parents=True)
                archive: dict[str, bytes] = {}          # what we must hold: last synced content of everything ever seen
                clock = 1_700_000_000
                big = lambda: b"".join(b'{"n":%d,"pad":"%s"}\n' % (rnd.randrange(10**6), b"x" * rnd.randrange(50, 300)) for _ in range(rnd.randrange(900, 1500)))  # noqa: E731
                small = lambda: b"".join(b'{"n":%d}\n' % rnd.randrange(10**6) for _ in range(rnd.randrange(1, 8)))  # noqa: E731
                for step in range(45):
                    files = sorted(self.snapshot_remote())
                    op = rnd.choice(["create", "create", "append", "append", "append", "rewrite", "delete", "touch", "none"])
                    name = rnd.choice(names)
                    if op == "create" or not files:
                        self.write(name, big() if rnd.random() < 0.4 else small(), mtime=(clock := clock + 1))
                    else:
                        name = rnd.choice(files)
                        path = self.remote_home / REL / name
                        if op == "append":
                            with path.open("ab") as fh:
                                fh.write(big() if rnd.random() < 0.3 else small())
                            os.utime(path, (clock := clock + 1,) * 2)
                        elif op == "rewrite":
                            keep = path.read_bytes()
                            new = (keep[: len(keep) // 2] + small()) if rnd.random() < 0.5 else bytes(reversed(keep))[: len(keep)]
                            path.write_bytes(new)
                            os.utime(path, (clock := clock + 1,) * 2)
                        elif op == "delete":
                            path.unlink()
                        elif op == "touch":
                            os.utime(path, (clock := clock + 1,) * 2)
                    if rnd.random() < 0.7 or step == 44:
                        warnings = self.sync_quiet()
                        self.assertEqual(warnings, [], f"seed {seed} step {step} op {op}")
                        remote = self.snapshot_remote()
                        archive.update(remote)
                        local = self.local_tree()
                        self.assertEqual(sorted(local), sorted(archive), f"seed {seed} step {step} op {op}: same files, deletions kept")
                        for k, v in archive.items():
                            self.assertEqual(local[k], v, f"seed {seed} step {step} op {op}: {k}")
                        self.assertFalse([p for p in (self.cache / "box").rglob("*.part")], "no temp files left behind")

    def sync_quiet(self) -> list[str]:
        root, fresh, note, warnings = collect.sync_remote_host("box")
        return warnings

    def test_an_interrupted_pull_keeps_what_arrived_and_resumes(self) -> None:
        for i in range(6):
            self.write(f"p/f{i}.jsonl", (b"%d" % i) * 40_000)         # 40 KB each
        with mock.patch.object(collect, "PULL_MAX_BYTES", 110_000):   # room for two files, not six
            warnings = self.sync_quiet()
        self.assertTrue(any("sync incomplete" in w and "will resume" in w for w in warnings), warnings)
        got = sorted(p.name for p in (self.cache / "box" / REL / "p").glob("*.jsonl"))
        self.assertTrue(0 < len(got) < 6, got)
        warnings = self.sync_quiet()
        self.assertEqual(warnings, [])
        self.assertEqual(len(list((self.cache / "box" / REL / "p").glob("*.jsonl"))), 6)
        last = collect.LAST_SYNC["box"]
        self.assertEqual((last["new"], last["unchanged"]), (6 - len(got), len(got)), "only the files that had not arrived were fetched")

    def test_a_damaged_or_foreign_state_file_just_means_a_fresh_start(self) -> None:
        self.write("p/a.jsonl", b"one\n")
        self.sync_quiet()
        state = self.cache / "box" / ".tokentab" / "sync-state.json"
        for junk in (b"{not json", b'{"v": 99}', b"[]", b"", b'{"v":1,"dirs":5,"files":null}'):
            state.write_bytes(junk)
            (self.cache / "box" / REL / "p" / "a.jsonl").unlink(missing_ok=True)
            self.assertEqual(self.sync_quiet(), [], junk)
            self.assertEqual((self.cache / "box" / REL / "p" / "a.jsonl").read_bytes(), b"one\n")

    def test_names_with_spaces_unicode_leading_dashes_and_quotes_arrive(self) -> None:
        weird = ["with space.jsonl", "ünïcode-日本.jsonl", "-leading-dash.jsonl", "it's quoted.jsonl", 'dq"uote.jsonl', "semi;colon.jsonl",
                 "dollar$HOME.jsonl", "back`tick`.jsonl", "star*.jsonl", "d i r/with space.jsonl"]
        for n in weird:
            self.write(n, n.encode("utf-8") + b"\n")
        self.assertEqual(self.sync_quiet(), [])
        for n in weird:
            self.assertEqual(self.cached(n).read_bytes(), n.encode("utf-8") + b"\n", n)
        self.commands.clear()
        self.assertEqual(self.sync_quiet(), [])
        self.assertEqual(self.tar_calls(), [], "and none of them look changed the second time")

    def test_a_filename_with_a_newline_is_ignored_not_trusted(self) -> None:
        self.write("ok.jsonl", b"fine\n")
        try:
            self.write("evil\n999999 1 ./../../escape.jsonl", b"nope\n")
        except OSError:
            self.skipTest("this filesystem cannot hold a newline in a name")
        self.assertEqual(self.sync_quiet(), [])
        self.assertEqual(self.cached("ok.jsonl").read_bytes(), b"fine\n")
        self.assertFalse((self.cache / "escape.jsonl").exists())
        self.assertFalse((self.cache / "box" / "escape.jsonl").exists())
        self.assertFalse([p for p in self.cache.rglob("escape*")])

    def test_a_remote_log_that_shrank_is_fetched_whole_not_appended(self) -> None:
        base = b'{"x":"' + b"y" * 300 + b'"}\n'
        self.write("p/big.jsonl", base * 1500, mtime=1_700_000_000)
        self.sync_quiet()
        self.write("p/big.jsonl", base * 900, mtime=1_700_000_100)   # truncated and rewritten
        self.sync_quiet()
        self.assertEqual(self.cached("p/big.jsonl").read_bytes(), base * 900)

    def test_tail_extension_works_across_many_sync_rounds(self) -> None:
        line = b'{"k":"' + b"z" * 100 + b'"}\n'
        content = line * 3000
        self.write("p/long.jsonl", content, mtime=1_700_000_000)
        self.sync_quiet()
        for r in range(1, 8):
            self.commands.clear()
            content += line * (r * 7)
            self.write("p/long.jsonl", content, mtime=1_700_000_000 + r)
            self.sync_quiet()
            self.assertEqual(self.cached("p/long.jsonl").read_bytes(), content, f"round {r}")
        self.assertEqual(len([c for c in self.commands if "tail -c" in c]), 1, "each round was one small tail")
        self.assertEqual(self.tar_calls(), [])

    def test_the_same_directory_name_in_two_vendors_is_kept_apart(self) -> None:
        other = self.remote_home / ".codex" / "sessions"
        other.mkdir(parents=True)
        (other / "x.jsonl").write_bytes(b"codex\n")
        self.write("p/x.jsonl", b"claude\n")
        self.sync_quiet()
        self.assertEqual((self.cache / "box" / ".codex" / "sessions" / "x.jsonl").read_bytes(), b"codex\n")
        self.assertEqual(self.cached("p/x.jsonl").read_bytes(), b"claude\n")

    def test_a_host_with_no_agent_data_is_reported_as_such(self) -> None:
        shutil_rmtree(self.remote_home / REL)
        root, fresh, note, warnings = collect.sync_remote_host("box")
        self.assertEqual((root, fresh, note), (None, False, "no agent data found"))

    def test_sqlite_files_are_copied_when_they_change_and_stale_sidecars_are_removed(self) -> None:
        db_dir = self.remote_home / ".hermes"
        db_dir.mkdir()
        (db_dir / "state.db").write_bytes(b"v1")
        (db_dir / "state.db-wal").write_bytes(b"wal1")
        self.write("p/a.jsonl", b"x\n")
        self.sync_quiet()
        local = self.cache / "box" / ".hermes"
        self.assertEqual((local / "state.db").read_bytes(), b"v1")
        self.assertEqual((local / "state.db-wal").read_bytes(), b"wal1")
        self.commands.clear()
        self.sync_quiet()
        self.assertEqual([c for c in self.commands if "scp" in c], [], "unchanged databases are not copied again")
        (db_dir / "state.db").write_bytes(b"v2-longer")
        (db_dir / "state.db-wal").unlink()
        os.utime(db_dir / "state.db", (1_800_000_000, 1_800_000_000))
        self.sync_quiet()
        self.assertEqual((local / "state.db").read_bytes(), b"v2-longer")
        self.assertFalse((local / "state.db-wal").exists(), "a -wal that is gone on the host must not linger next to a new database")


def shutil_rmtree(p: pathlib.Path) -> None:
    import shutil
    shutil.rmtree(p, ignore_errors=True)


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
