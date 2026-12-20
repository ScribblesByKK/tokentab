"""The incremental Claude log index: parse once, then only what was appended; same answers as a full read."""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import usage_index  # noqa: E402


def parse_ts(ts):
    return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None


def strip(m: str) -> str:
    return m[len("claude-"):] if m.startswith("claude-") else m


def line(mid: str, ts: str, toks: int = 10, cwd: str = "/work/app", sid: str = "s1", extra: dict | None = None) -> bytes:
    obj = {"sessionId": sid, "cwd": cwd, "timestamp": ts, "uuid": "u-" + mid,
           "message": {"id": mid, "model": "claude-sonnet-4", "usage": {"input_tokens": toks, "output_tokens": 0,
                                                                         "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}}
    obj.update(extra or {})
    return (json.dumps(obj) + "\n").encode()


class TestUsageIndex(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = pathlib.Path(self._tmp.name)
        self.pdir = base / "projects"
        (self.pdir / "-work-app").mkdir(parents=True)
        self.idx = usage_index.UsageIndex(base / "idx.db")
        self.addCleanup(lambda: self.idx.close())

    def log(self, name: str = "s1.jsonl", proj: str = "-work-app") -> pathlib.Path:
        return self.pdir / proj / name

    def update(self, machine: str = "m") -> dict:
        return self.idx.update(machine, self.pdir, parse_ts, strip)

    def tokens(self, machine: str = "m", since: str | None = None) -> int:
        return sum(t for _k, t, _n in self.idx.aggregates(machine, since)["hourly"])

    def test_unchanged_files_are_not_read_again_and_appends_cost_only_the_new_bytes(self) -> None:
        p = self.log()
        p.write_bytes(line("a", "2026-01-01T10:00:00+00:00") + line("b", "2026-01-01T11:00:00+00:00"))
        first = self.update()
        self.assertEqual((first["parsed"], first["appended"]), (1, 0))
        self.assertEqual(self.tokens(), 20)
        again = self.update()
        self.assertEqual((again["parsed"], again["appended"], again["bytes"]), (0, 0, 0))
        added = line("c", "2026-01-01T12:00:00+00:00", toks=5)
        with p.open("ab") as f:
            f.write(added)
        third = self.update()
        self.assertEqual((third["parsed"], third["appended"], third["bytes"]), (0, 1, len(added)))
        self.assertEqual(self.tokens(), 25)

    def test_rewritten_file_is_read_again_from_the_top(self) -> None:
        p = self.log()
        p.write_bytes(line("a", "2026-01-01T10:00:00+00:00", toks=7) + line("b", "2026-01-01T11:00:00+00:00", toks=7))
        self.update()
        p.write_bytes(line("x", "2026-01-02T10:00:00+00:00", toks=3) * 1 + line("y", "2026-01-02T11:00:00+00:00", toks=4))
        os.utime(p, (1, 1))
        stats = self.update()
        self.assertEqual(stats["parsed"], 1)
        self.assertEqual(self.tokens(), 7)   # old rows replaced, not added to

    def test_a_half_written_last_line_is_picked_up_once_it_is_complete(self) -> None:
        p = self.log()
        full = line("b", "2026-01-01T11:00:00+00:00", toks=9)
        p.write_bytes(line("a", "2026-01-01T10:00:00+00:00") + full[:30])
        self.update()
        self.assertEqual(self.tokens(), 10)
        with p.open("ab") as f:
            f.write(full[30:])
        self.update()
        self.assertEqual(self.tokens(), 19)

    def test_same_message_in_two_files_counts_once(self) -> None:
        self.log("s1.jsonl").write_bytes(line("dup", "2026-01-01T10:00:00+00:00", toks=10))
        self.log("s2.jsonl").write_bytes(line("dup", "2026-01-01T10:00:00+00:00", toks=10, sid="s2"))
        self.update()
        self.assertEqual(self.tokens(), 10)

    def test_machines_are_kept_apart(self) -> None:
        self.log().write_bytes(line("a", "2026-01-01T10:00:00+00:00"))
        self.update("one")
        self.update("two")
        self.assertEqual((self.tokens("one"), self.tokens("two")), (10, 10))

    def test_since_filters_the_aggregates_not_the_stored_events(self) -> None:
        self.log().write_bytes(line("a", "2026-01-01T10:00:00+00:00", toks=1) + line("b", "2026-03-01T10:00:00+00:00", toks=2))
        self.update()
        self.assertEqual(self.tokens(since="2026-02-01"), 2)
        self.assertEqual(self.tokens(), 3)

    def test_logs_that_left_the_disk_drop_out_of_the_totals_and_return_with_the_file(self) -> None:
        keep, gone = self.log("keep.jsonl"), self.log("gone.jsonl")
        keep.write_bytes(line("a", "2026-01-01T10:00:00+00:00", toks=1))
        gone.write_bytes(line("b", "2026-01-01T10:00:00+00:00", toks=2, sid="g"))
        self.update()
        data = gone.read_bytes()
        gone.unlink()
        self.update()
        self.assertEqual(self.tokens(), 1)
        gone.write_bytes(data)
        os.utime(gone, (2, 2))
        self.update()
        self.assertEqual(self.tokens(), 3)

    def test_titles_branches_effort_and_directory_cwds(self) -> None:
        p = self.log()
        p.write_bytes(
            json.dumps({"type": "ai-title", "aiTitle": "Fix the thing", "sessionId": "s1"}).encode() + b"\n"
            + line("a", "2026-01-01T10:00:00+00:00", extra={"gitBranch": "feat/x", "effort": "high"})
            + line("b", "2026-01-01T11:00:00+00:00", extra={"gitBranch": "feat/x"})
            + line("c", "2026-01-01T12:00:00+00:00", extra={"gitBranch": "HEAD"}))
        self.update()
        agg = self.idx.aggregates("m", None)
        self.assertEqual(agg["sess_titles"], {"s1": "Fix the thing"})
        self.assertEqual(agg["sess_branches"]["s1"], {"feat/x": 2})
        self.assertEqual(agg["sess_efforts"]["s1"], {"high": 1})
        self.assertEqual(agg["dir_cwds"]["-work-app"], {"/work/app": 3})
        self.assertEqual(agg["all_cwds"], {"/work/app"})
        self.assertEqual(agg["sess_cwd_tokens"]["s1"], {"/work/app": 30})
        self.assertEqual(agg["pdm_cwd_tokens"][("-work-app", "2026-01-01", "sonnet-4")], {"/work/app": 30})

    def test_a_new_schema_version_rebuilds_instead_of_misreading(self) -> None:
        self.log().write_bytes(line("a", "2026-01-01T10:00:00+00:00"))
        self.update()
        path = pathlib.Path(self._tmp.name) / "idx.db"
        self.idx.db.execute("UPDATE meta SET v='0' WHERE k='version'")
        self.idx.db.commit()
        self.idx.close()
        self.idx = usage_index.UsageIndex(path)
        self.assertEqual(self.tokens(), 0)
        self.update()
        self.assertEqual(self.tokens(), 10)


if __name__ == "__main__":
    unittest.main()
