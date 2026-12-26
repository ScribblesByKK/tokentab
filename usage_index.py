"""Incremental index of Claude Code session logs.

Reading every JSONL log on every run costs time proportional to all history. Logs are append-only, so instead each
file is parsed once, and afterwards only the bytes added since the last run. What the dashboard needs from the logs
(hourly activity, which working directory each token was spent in, session titles/branches/effort) is kept in a small
SQLite database and aggregated there.

Files that vanish from disk (Claude Code prunes old transcripts) stay in the database but are left out of the
aggregates, so they line up with ccusage, which can only price what is still on disk.
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
from collections import Counter, defaultdict
from typing import Callable

SCHEMA_VERSION = 3
TAIL_CHECK = 64   # bytes before the parse offset that must be unchanged for an append-only update

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS files (
  id INTEGER PRIMARY KEY, machine TEXT NOT NULL, path TEXT NOT NULL, proj TEXT NOT NULL,
  size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, offset INTEGER NOT NULL, head BLOB, tail BLOB,
  present INTEGER NOT NULL DEFAULT 1, UNIQUE (machine, path));
CREATE TABLE IF NOT EXISTS events (
  fid INTEGER NOT NULL, machine TEXT NOT NULL, mid TEXT, date TEXT NOT NULL, wd INTEGER NOT NULL, hour INTEGER NOT NULL,
  model TEXT NOT NULL, toks INTEGER NOT NULL, cwd TEXT NOT NULL, sid TEXT NOT NULL, proj TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ev_mid ON events (machine, mid) WHERE mid IS NOT NULL;
CREATE INDEX IF NOT EXISTS ev_fid ON events (fid);
CREATE INDEX IF NOT EXISTS ev_date ON events (machine, date);
CREATE TABLE IF NOT EXISTS sess_meta (fid INTEGER NOT NULL, sid TEXT NOT NULL, kind TEXT NOT NULL, val TEXT NOT NULL, n INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS sm_fid ON sess_meta (fid);
CREATE TABLE IF NOT EXISTS file_cwds (fid INTEGER NOT NULL, cwd TEXT NOT NULL, n INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS fc_fid ON file_cwds (fid);
"""


class _Parsed:
    __slots__ = ("events", "titles", "branches", "efforts", "cwds", "end")

    def __init__(self) -> None:
        self.events: list[tuple] = []
        self.titles: dict[str, str] = {}
        self.branches: dict[str, Counter] = defaultdict(Counter)
        self.efforts: dict[str, Counter] = defaultdict(Counter)
        self.cwds: Counter = Counter()
        self.end = 0   # byte offset just past the last line we consumed


def parse_log(path: pathlib.Path, start: int, parse_ts: Callable, strip_model: Callable[[str], str],
              default_sid: str | None) -> _Parsed:
    """Parse one JSONL log from byte `start`. Mirrors what the dashboard has always taken from these files."""
    out = _Parsed()
    out.end = start
    with path.open("rb") as fh:
        fh.seek(start)
        pos = start
        for raw in fh:
            complete = raw.endswith(b"\n")
            line = raw.decode("utf-8", errors="ignore")
            if '"usage"' not in line and '"cwd"' not in line and '"aiTitle"' not in line and '"gitBranch"' not in line:
                if complete:
                    pos += len(raw)
                    out.end = pos
                continue
            try:
                obj = json.loads(line)
            except Exception:
                if complete:       # a damaged line is skipped for good; an unterminated one may still be being written
                    pos += len(raw)
                    out.end = pos
                continue
            pos += len(raw)
            out.end = pos
            if not isinstance(obj, dict):
                continue
            sid_any = obj.get("sessionId") or default_sid
            if obj.get("type") == "ai-title" and obj.get("aiTitle") and sid_any:
                out.titles[sid_any] = str(obj["aiTitle"]).strip()[:120]
                continue
            if sid_any:
                gb = obj.get("gitBranch")
                if gb and gb != "HEAD":
                    out.branches[sid_any][str(gb)] += 1
                eff = obj.get("perTurnEffort") or obj.get("effort")
                if eff:
                    out.efforts[sid_any][str(eff)] += 1
            cwd = obj.get("cwd") or ""
            if cwd:
                out.cwds[cwd] += 1
            if '"usage"' not in line:
                continue
            msg = obj.get("message")
            if not isinstance(msg, dict):
                continue
            usage = msg.get("usage")
            if not isinstance(usage, dict):
                continue
            dt = parse_ts(obj.get("timestamp"))
            if dt is None:
                continue
            toks = sum(int(usage.get(k, 0) or 0) for k in
                       ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            mid = msg.get("id") or obj.get("uuid") or None
            out.events.append((
                str(mid) if mid else None, dt.strftime("%Y-%m-%d"), dt.weekday(), dt.hour,
                strip_model(str(msg.get("model") or "")), toks, cwd, obj.get("sessionId") or default_sid or "",
            ))
    return out


class UsageIndex:
    def __init__(self, path: pathlib.Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), timeout=60)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        row = None
        try:
            row = self.db.execute("SELECT v FROM meta WHERE k='version'").fetchone()
        except sqlite3.DatabaseError:
            pass
        if not row or row[0] != str(SCHEMA_VERSION):
            for t in ("events", "sess_meta", "file_cwds", "files", "meta"):
                self.db.execute(f"DROP TABLE IF EXISTS {t}")
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT OR REPLACE INTO meta(k, v) VALUES ('version', ?)", (str(SCHEMA_VERSION),))
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    # ---- update ---------------------------------------------------------------------------------------------------
    def update(self, machine: str, pdir: pathlib.Path, parse_ts: Callable, strip_model: Callable[[str], str]) -> dict:
        """Bring the index for <machine> up to date with the logs under pdir. Returns counters."""
        stats = {"files": 0, "parsed": 0, "appended": 0, "unreadable": 0, "bytes": 0}
        on_disk: set[str] = set()
        known = {r[1]: r for r in self.db.execute(
            "SELECT id, path, size, mtime_ns, offset, tail, head FROM files WHERE machine=?", (machine,))}
        for proj_dir in sorted(pdir.iterdir()):
            if not proj_dir.is_dir():
                continue
            for jf in proj_dir.rglob("*.jsonl"):
                rel = jf.relative_to(pdir).as_posix()
                on_disk.add(rel)
                stats["files"] += 1
                try:
                    st = jf.stat()
                except OSError:
                    stats["unreadable"] += 1
                    continue
                rec = known.get(rel)
                try:
                    self._refresh_file(machine, proj_dir.name, rel, jf, st, rec, parse_ts, strip_model, stats)
                except OSError:
                    stats["unreadable"] += 1
        # files that left the disk: keep their rows, drop them from the aggregates
        gone = [r[0] for p, r in known.items() if p not in on_disk]
        if gone:
            self.db.executemany("UPDATE files SET present=0 WHERE id=?", [(i,) for i in gone])
        back = [r[0] for p, r in known.items() if p in on_disk]
        if back:
            self.db.executemany("UPDATE files SET present=1 WHERE id=? AND present=0", [(i,) for i in back])
        self.db.commit()
        return stats

    def _refresh_file(self, machine: str, proj: str, rel: str, jf: pathlib.Path, st, rec, parse_ts, strip_model, stats) -> None:
        mtime_ns = st.st_mtime_ns
        default_sid = jf.stem if jf.parent.name == proj else None
        start = 0
        fid = None
        if rec is not None:
            fid, _path, size0, mtime0, offset0, tail0, head0 = rec
            if st.st_size == size0 and mtime_ns == mtime0:
                return
            # Logs only ever grow. Same size with a new mtime, or a changed first/last bytes, means it was rewritten.
            if (offset0 > 0 and st.st_size > size0 and st.st_size >= offset0
                    and self._prefix_intact(jf, offset0, tail0) and self._head(jf) == bytes(head0 or b"")):
                start = offset0   # only appended to: parse just the new bytes
        if rec is not None and start == 0:
            self._forget(fid)
        parsed = parse_log(jf, start, parse_ts, strip_model, default_sid)
        tail = self._read_tail(jf, parsed.end)
        with self.db:
            if fid is None:
                cur = self.db.execute(
                    "INSERT INTO files(machine, path, proj, size, mtime_ns, offset, tail, head) VALUES (?,?,?,?,?,?,?,?)",
                    (machine, rel, proj, st.st_size, mtime_ns, parsed.end, tail, self._head(jf)))
                fid = cur.lastrowid
            else:
                self.db.execute("UPDATE files SET size=?, mtime_ns=?, offset=?, tail=?, head=?, present=1 WHERE id=?",
                                (st.st_size, mtime_ns, parsed.end, tail, self._head(jf), fid))
            self.db.executemany(
                "INSERT INTO events(fid, machine, mid, date, wd, hour, model, toks, cwd, sid, proj) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [(fid, machine, e[0], e[1], e[2], e[3], e[4], e[5], e[6], e[7], proj) for e in parsed.events])
            rows = [(fid, sid, "title", t, 0) for sid, t in parsed.titles.items()]
            rows += [(fid, sid, "branch", v, n) for sid, c in parsed.branches.items() for v, n in c.items()]
            rows += [(fid, sid, "effort", v, n) for sid, c in parsed.efforts.items() for v, n in c.items()]
            self.db.executemany("INSERT INTO sess_meta VALUES (?,?,?,?,?)", rows)
            self.db.executemany("INSERT INTO file_cwds VALUES (?,?,?)", [(fid, c, n) for c, n in parsed.cwds.items()])
        stats["appended" if start else "parsed"] += 1
        stats["bytes"] += max(parsed.end - start, 0)

    def _forget(self, fid: int) -> None:
        with self.db:
            for t in ("events", "sess_meta", "file_cwds"):
                self.db.execute(f"DELETE FROM {t} WHERE fid=?", (fid,))

    @staticmethod
    def _read_tail(path: pathlib.Path, offset: int) -> bytes:
        if offset <= 0:
            return b""
        with path.open("rb") as fh:
            fh.seek(max(offset - TAIL_CHECK, 0))
            return fh.read(min(offset, TAIL_CHECK))

    @staticmethod
    def _head(path: pathlib.Path) -> bytes:
        with path.open("rb") as fh:
            return fh.read(TAIL_CHECK)

    @classmethod
    def _prefix_intact(cls, path: pathlib.Path, offset: int, tail: bytes | None) -> bool:
        return bool(tail) and cls._read_tail(path, offset) == bytes(tail)

    # ---- aggregates -----------------------------------------------------------------------------------------------
    def aggregates(self, machine: str, since_iso: str | None) -> dict:
        q = self.db
        since = since_iso or ""
        out: dict = {}
        # One row per message id (a resumed session copies earlier messages into a new file), counting only logs that
        # are still on disk, exactly as ccusage sees them. Computed here rather than at insert time so that a log
        # leaving the disk (or being re-read) cannot take a message with it that another log still holds.
        q.execute("CREATE TEMP TABLE IF NOT EXISTS winners (rid INTEGER PRIMARY KEY)")
        q.execute("DELETE FROM winners")
        # When copies disagree about project/cwd, the log with the lowest path wins, so the answer never depends on the
        # order logs were first read in.
        q.execute("INSERT INTO winners SELECT rid FROM (SELECT e.rowid AS rid, ROW_NUMBER() OVER "
                  "(PARTITION BY e.mid ORDER BY f.path, e.rowid) AS rn FROM events e JOIN files f ON f.id=e.fid "
                  "WHERE e.machine=? AND f.present=1 AND e.mid IS NOT NULL) WHERE rn=1", (machine,))
        q.execute("INSERT INTO winners SELECT e.rowid FROM events e JOIN files f ON f.id=e.fid "
                  "WHERE e.machine=? AND f.present=1 AND e.mid IS NULL", (machine,))
        out["hourly"] = [
            ((d, wd, h, model), toks, n) for d, wd, h, model, toks, n in q.execute(
                "SELECT e.date, e.wd, e.hour, e.model, SUM(e.toks), COUNT(*) FROM events e JOIN winners w ON w.rid=e.rowid "
                "WHERE e.date>=? GROUP BY e.date, e.wd, e.hour, e.model", (since,))]
        pdm: dict[tuple[str, str, str], Counter] = defaultdict(Counter)
        for proj, d, model, cwd, toks in q.execute(
                "SELECT e.proj, e.date, e.model, e.cwd, SUM(e.toks) FROM events e JOIN winners w ON w.rid=e.rowid "
                "WHERE e.date>=? AND e.cwd!='' AND e.toks>0 AND e.model!='' "
                "GROUP BY e.proj, e.date, e.model, e.cwd", (since,)):
            pdm[(proj, d, model)][cwd] += toks
        sess: dict[str, Counter] = defaultdict(Counter)
        for sid, cwd, toks in q.execute(
                "SELECT e.sid, e.cwd, SUM(e.toks) FROM events e JOIN winners w ON w.rid=e.rowid "
                "WHERE e.date>=? AND e.cwd!='' AND e.toks>0 AND e.sid!='' "
                "GROUP BY e.sid, e.cwd", (since,)):
            sess[sid][cwd] += toks
        dir_cwds: dict[str, Counter] = defaultdict(Counter)
        for proj, cwd, n in q.execute(
                "SELECT f.proj, c.cwd, SUM(c.n) FROM file_cwds c JOIN files f ON f.id=c.fid "
                "WHERE f.machine=? AND f.present=1 GROUP BY f.proj, c.cwd", (machine,)):
            dir_cwds[proj][cwd] += n
        titles: dict[str, str] = {}
        for sid, val in q.execute(
                "SELECT m.sid, m.val FROM sess_meta m JOIN files f ON f.id=m.fid "
                "WHERE f.machine=? AND f.present=1 AND m.kind='title' ORDER BY m.fid, m.rowid", (machine,)):
            titles[sid] = val
        branches: dict[str, Counter] = defaultdict(Counter)
        efforts: dict[str, Counter] = defaultdict(Counter)
        for sid, kind, val, n in q.execute(
                "SELECT m.sid, m.kind, m.val, SUM(m.n) FROM sess_meta m JOIN files f ON f.id=m.fid "
                "WHERE f.machine=? AND f.present=1 AND m.kind IN ('branch','effort') GROUP BY m.sid, m.kind, m.val", (machine,)):
            (branches if kind == "branch" else efforts)[sid][val] += n
        out.update(pdm_cwd_tokens=pdm, sess_cwd_tokens=sess, dir_cwds=dir_cwds, sess_titles=titles,
                   sess_branches=branches, sess_efforts=efforts)
        out["all_cwds"] = {cwd for c in dir_cwds.values() for cwd in c}
        return out
