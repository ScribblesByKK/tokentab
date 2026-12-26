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
    """Like collect.parse_iso_local: a bad or missing timestamp is None, not an error."""
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None
    except ValueError:
        return None


def strip(m: str) -> str:
    return m[len("claude-"):] if m.startswith("claude-") else m


def line(mid: str, ts: str, toks: int = 10, cwd: str = "/work/app", sid: str = "s1", model: str = "claude-sonnet-4",
         extra: dict | None = None) -> bytes:
    obj = {"sessionId": sid, "cwd": cwd, "timestamp": ts, "uuid": "u-" + mid,
           "message": {"id": mid, "model": model, "usage": {"input_tokens": toks, "output_tokens": 0,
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

    def test_a_message_survives_when_the_log_that_held_it_first_is_pruned(self) -> None:
        # A resumed session copies earlier messages into a new log. If the original is pruned, the copy must still count
        # (ccusage reads the surviving file), even though the index first saw the message in the original.
        old, new = self.log("old.jsonl"), self.log("new.jsonl")
        old.write_bytes(line("dup", "2026-01-01T10:00:00+00:00", toks=10))
        self.update()
        new.write_bytes(line("dup", "2026-01-01T10:00:00+00:00", toks=10) + line("fresh", "2026-01-02T10:00:00+00:00", toks=1))
        self.update()
        self.assertEqual(self.tokens(), 11)
        old.unlink()
        self.update()
        self.assertEqual(self.tokens(), 11)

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

    def test_junk_lines_non_objects_and_events_without_usable_fields_are_skipped(self) -> None:
        p = self.log()
        good = line("ok", "2026-01-01T10:00:00+00:00", toks=5)
        p.write_bytes(
            b"\n" + b"not json but has \"usage\" in it\n" + b"[1, 2, \"usage\"]\n"
            + b'{"sessionId":"s1","message":"usage is a string","timestamp":"2026-01-01T10:00:00Z"}\n'
            + b'{"sessionId":"s1","message":{"usage":"x"},"timestamp":"2026-01-01T10:00:00Z"}\n'
            + b'{"sessionId":"s1","message":{"usage":{"input_tokens":3}},"timestamp":"nonsense-time"}\n'
            + b'{"type":"user","message":{"content":"a line that mentions neither of the markers"}}\n'
            + good)
        self.update()
        self.assertEqual(self.tokens(), 5)
        again = self.update()
        self.assertEqual((again["parsed"], again["appended"]), (0, 0), "damaged lines are not read again")

    def test_a_file_that_cannot_be_read_is_counted_and_the_rest_still_indexed(self) -> None:
        a, b = self.log("a.jsonl"), self.log("b.jsonl")
        a.write_bytes(line("a", "2026-01-01T10:00:00+00:00", toks=1, sid="a"))
        b.write_bytes(line("b", "2026-01-01T10:00:00+00:00", toks=2, sid="b"))
        real_stat = pathlib.Path.stat

        def stat(self_, *args, **kw):
            if self_.name == "a.jsonl":
                raise PermissionError("denied")
            return real_stat(self_, *args, **kw)

        from unittest import mock
        with mock.patch.object(pathlib.Path, "stat", stat):
            st = self.update()
        self.assertEqual((st["unreadable"], st["files"]), (1, 2))
        self.assertEqual(self.tokens(), 2)
        real_open = pathlib.Path.open

        def opener(self_, *args, **kw):
            if self_.name == "b.jsonl":
                raise PermissionError("denied")
            return real_open(self_, *args, **kw)

        b.write_bytes(line("b", "2026-01-01T10:00:00+00:00", toks=2, sid="b") + line("b2", "2026-01-01T11:00:00+00:00", toks=9, sid="b"))
        with mock.patch.object(pathlib.Path, "open", opener):
            st = self.update()
        self.assertGreaterEqual(st["unreadable"], 1)
        self.assertEqual(self.update()["unreadable"], 0)
        self.assertEqual(self.tokens(), 12)

    def test_reading_the_tail_of_a_file_that_is_still_zero_bytes_in(self) -> None:
        p = self.log()
        p.write_bytes(b"")
        self.assertEqual(usage_index.UsageIndex._read_tail(p, 0), b"")
        self.update()
        self.assertEqual(self.tokens(), 0)

    def test_hourly_buckets_preserve_model_breakdown(self) -> None:
        p = self.log()
        p.write_bytes(
            line("a", "2026-01-01T10:00:00+00:00", model="claude-opus-4", toks=100)
            + line("b", "2026-01-01T10:30:00+00:00", model="claude-sonnet-4", toks=40)
            + line("c", "2026-01-01T10:45:00+00:00", model="claude-opus-4", toks=20)
        )
        self.update()
        hourly = sorted(self.idx.aggregates("m", None)["hourly"])
        self.assertEqual(
            hourly,
            [
                (("2026-01-01", 3, 10, "opus-4"), 120, 2),
                (("2026-01-01", 3, 10, "sonnet-4"), 40, 1),
            ],
        )


def normalise(agg: dict) -> dict:
    """Aggregates in a form two indexes can be compared by."""
    return {
        "hourly": sorted(agg["hourly"]),
        "pdm": {k: dict(v) for k, v in agg["pdm_cwd_tokens"].items()},
        "sess": {k: dict(v) for k, v in agg["sess_cwd_tokens"].items()},
        "dir_cwds": {k: dict(v) for k, v in agg["dir_cwds"].items()},
        "titles": dict(agg["sess_titles"]),
        "branches": {k: dict(v) for k, v in agg["sess_branches"].items()},
        "efforts": {k: dict(v) for k, v in agg["sess_efforts"].items()},
        "all_cwds": sorted(agg["all_cwds"]),
    }


class TestIncrementalEqualsFullRead(unittest.TestCase):
    """Whatever happens to the logs between runs, the incremental index must answer exactly as one built from scratch."""

    PROJECTS = ("-work-api", "-work-web", "-home-me")
    CWDS = ("/work/api", "/work/web", "/home/me", "/work/api/.claude/worktrees/x")

    def make_line(self, rnd, sid: str, cwd: str, day: int, counter: list[int], dup_pool: list[bytes]) -> bytes:
        kind = rnd.random()
        if kind < 0.1:
            return (json.dumps({"type": "ai-title", "aiTitle": f"title {sid} {counter[0]}", "sessionId": sid}) + "\n").encode()
        if kind < 0.18 and dup_pool:
            return rnd.choice(dup_pool)           # the same message, copied into another log (resumed session)
        counter[0] += 1
        ts = f"2026-02-{day:02d}T{rnd.randrange(24):02d}:{rnd.randrange(60):02d}:00+00:00"
        extra = {}
        if rnd.random() < 0.5:
            extra["gitBranch"] = rnd.choice(["main", "feat/x", "HEAD"])
        if rnd.random() < 0.3:
            extra["effort"] = rnd.choice(["low", "high"])
        b = line(f"m{counter[0]}", ts, toks=rnd.randrange(0, 400), cwd=rnd.choice([cwd, cwd, ""]), sid=sid, extra=extra)
        if rnd.random() < 0.3:
            dup_pool.append(b)
        return b

    def run_sequence(self, seed: int, steps: int = 70) -> None:
        import random
        rnd = random.Random(seed)
        with tempfile.TemporaryDirectory() as td:
            base = pathlib.Path(td)
            pdir = base / "projects"
            for p in self.PROJECTS:
                (pdir / p).mkdir(parents=True)
            idx = usage_index.UsageIndex(base / "inc.db")
            counter, dup_pool, clock = [0], [], [1_000]
            try:
                for step in range(steps):
                    files = sorted(pdir.rglob("*.jsonl"))
                    op = rnd.choice(["create", "create", "append", "append", "append", "partial", "rewrite", "delete", "touch", "none"])
                    if op == "create" or not files:
                        proj = rnd.choice(self.PROJECTS)
                        name = f"s{rnd.randrange(10_000)}.jsonl"
                        sub = pdir / proj / (name if rnd.random() < 0.8 else f"sub/{name}")
                        sub.parent.mkdir(parents=True, exist_ok=True)
                        sid = sub.stem
                        data = b"".join(self.make_line(rnd, sid, rnd.choice(self.CWDS), rnd.randrange(1, 28), counter, dup_pool) for _ in range(rnd.randrange(1, 9)))
                        sub.write_bytes(data)
                        clock[0] += 1
                        os.utime(sub, ns=(clock[0] * 10**9, clock[0] * 10**9))
                    else:
                        f = rnd.choice(files)
                        sid = f.stem
                        if op == "append":
                            with f.open("ab") as fh:
                                fh.write(b"".join(self.make_line(rnd, sid, rnd.choice(self.CWDS), rnd.randrange(1, 28), counter, dup_pool) for _ in range(rnd.randrange(1, 6))))
                        elif op == "partial":                         # a writer caught mid-line, finished by a later append
                            half = self.make_line(rnd, sid, rnd.choice(self.CWDS), 5, counter, dup_pool)
                            cut = rnd.randrange(1, len(half))
                            with f.open("ab") as fh:
                                fh.write(half[:cut])
                            clock[0] += 1
                            os.utime(f, ns=(clock[0] * 10**9, clock[0] * 10**9))
                            idx.update("m", pdir, parse_ts, strip)
                            with f.open("ab") as fh:
                                fh.write(half[cut:])
                        elif op == "rewrite":
                            f.write_bytes(b"".join(self.make_line(rnd, sid, rnd.choice(self.CWDS), rnd.randrange(1, 28), counter, dup_pool) for _ in range(rnd.randrange(1, 7))))
                        elif op == "delete":
                            f.unlink()
                        if op != "delete":
                            clock[0] += 1
                            os.utime(f, ns=(clock[0] * 10**9, clock[0] * 10**9))
                    idx.update("m", pdir, parse_ts, strip)
                    if step % 5 == 0 or step == steps - 1:
                        fresh = usage_index.UsageIndex(base / f"fresh-{seed}-{step}.db")
                        try:
                            fresh.update("m", pdir, parse_ts, strip)
                            for since in (None, "2026-02-10"):
                                self.assertEqual(normalise(idx.aggregates("m", since)), normalise(fresh.aggregates("m", since)),
                                                 f"seed {seed} step {step} op {op} since {since}")
                        finally:
                            fresh.close()
            finally:
                idx.close()

    def test_random_histories_match_a_fresh_read(self) -> None:
        for seed in range(8):
            with self.subTest(seed=seed):
                self.run_sequence(seed)


if __name__ == "__main__":
    unittest.main()
