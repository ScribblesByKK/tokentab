"""Unit tests for collect.py and server.py reliability fixes."""
from __future__ import annotations

import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import unittest
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import collect  # noqa: E402
import server  # noqa: E402


def _create_summaries_db(db_path: pathlib.Path, rows: list[tuple[str, str, str]], wal: bool = True) -> None:
    con = sqlite3.connect(str(db_path))
    if wal:
        con.execute("PRAGMA journal_mode=WAL")
    con.execute(
        "CREATE TABLE conversation_summaries ("
        "conversation_id TEXT PRIMARY KEY, "
        "title TEXT NOT NULL DEFAULT '', "
        "workspace_uris TEXT NOT NULL DEFAULT '')"
    )
    con.executemany(
        "INSERT INTO conversation_summaries (conversation_id, title, workspace_uris) VALUES (?, ?, ?)",
        rows,
    )
    con.commit()
    con.close()


class TestAntigravitySummaries(unittest.TestCase):
    def test_wal_db_in_readonly_dir_without_sidecars(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ag_dir = pathlib.Path(td)
            db_path = ag_dir / "conversation_summaries.db"
            _create_summaries_db(
                db_path,
                [("conv-1", "My Session", '["file:///home/user/repo"]')],
                wal=True,
            )
            for suffix in ("-wal", "-shm"):
                (ag_dir / (db_path.name + suffix)).unlink(missing_ok=True)
            os.chmod(db_path, 0o444)
            os.chmod(ag_dir, 0o555)
            warnings: list[str] = []
            try:
                out = collect.load_antigravity_summaries(ag_dir, warnings=warnings)
            finally:
                os.chmod(ag_dir, 0o755)
                os.chmod(db_path, 0o644)

            self.assertEqual(warnings, [])
            self.assertEqual(
                out,
                {"conv-1": {"title": "My Session", "workspace": "file:///home/user/repo"}},
            )

    def test_wal_db_reads_uncheckpointed_wal_rows(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ag_dir = pathlib.Path(td)
            db_path = ag_dir / "conversation_summaries.db"
            _create_summaries_db(db_path, [("conv-1", "Old", '["file:///a"]')], wal=True)
            # Keep a writer open with autocheckpoint off so conv-2 stays in -wal
            writer = sqlite3.connect(str(db_path))
            writer.execute("PRAGMA wal_autocheckpoint=0")
            writer.execute(
                "INSERT INTO conversation_summaries (conversation_id, title, workspace_uris) VALUES (?, ?, ?)",
                ("conv-2", "Fresh WAL", '["file:///b"]'),
            )
            writer.commit()
            try:
                warnings: list[str] = []
                out = collect.load_antigravity_summaries(ag_dir, warnings=warnings)
                self.assertEqual(warnings, [])
                self.assertIn("conv-1", out)
                self.assertIn("conv-2", out)
                self.assertEqual(out["conv-2"]["title"], "Fresh WAL")
            finally:
                writer.close()

    def test_empty_db_returns_empty_without_warning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ag_dir = pathlib.Path(td)
            con = sqlite3.connect(str(ag_dir / "conversation_summaries.db"))
            con.close()
            warnings: list[str] = []
            out = collect.load_antigravity_summaries(ag_dir, warnings=warnings)
            self.assertEqual(out, {})
            self.assertEqual(warnings, [])

    def test_unexpected_schema_warns(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ag_dir = pathlib.Path(td)
            con = sqlite3.connect(str(ag_dir / "conversation_summaries.db"))
            con.execute("CREATE TABLE other_table (id TEXT)")
            con.commit()
            con.close()
            warnings: list[str] = []
            out = collect.load_antigravity_summaries(ag_dir, warnings=warnings)
            self.assertEqual(out, {})
            self.assertEqual(len(warnings), 1)
            self.assertIn("missing conversation_summaries", warnings[0])

    def test_corrupt_db_warns(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ag_dir = pathlib.Path(td)
            (ag_dir / "conversation_summaries.db").write_bytes(b"not a sqlite db")
            warnings: list[str] = []
            out = collect.load_antigravity_summaries(ag_dir, warnings=warnings)
            self.assertEqual(out, {})
            self.assertEqual(len(warnings), 1)
            self.assertIn("failed to read", warnings[0])


class TestAntigravityCollectorWarnings(unittest.TestCase):
    def test_missing_summary_metadata_emits_warning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = pathlib.Path(td)
            tfile = home / ".gemini" / "antigravity-cli" / "brain" / "orphan-conv" / ".system_generated" / "logs" / "transcript.jsonl"
            tfile.parent.mkdir(parents=True)
            tfile.write_text(
                json.dumps(
                    {
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-18T10:00:00Z",
                        "model": "gemini-helium-high",
                        "input_tokens": 100,
                        "output_tokens": 50,
                        "cache_read_tokens": 0,
                        "cache_creation_tokens": 0,
                    }
                )
                + "\n"
            )
            resolver = collect.OriginResolver("local", {})
            daily: list[dict] = []
            sessions: list[dict] = []
            hourly = defaultdict(lambda: {"tokens": 0, "events": 0, "cost": 0.0})
            unpriced: set[str] = set()
            warnings: list[str] = []

            found = collect.collect_antigravity_for_machine(
                [], "local", home, None, {}, {}, resolver, False,
                daily, sessions, hourly, unpriced, warnings=warnings,
            )
            self.assertTrue(found)
            self.assertEqual(daily[0]["project"], "(no project)")
            self.assertTrue(any("missing summary metadata" in w for w in warnings))


class TestOverridesAndNormalization(unittest.TestCase):
    def test_merge_config_with_overrides(self) -> None:
        cfg = {
            "vendors": {"antigravity": {"plan": "Pro", "monthlyFee": 20, "billing": "subscription"}},
            "customPricing": {"models": {}},
        }
        ov = {
            "vendorOverrides": {"antigravity": {"monthlyFee": 0, "plan": "Trial"}},
            "modelRates": {"gemini-helium-high": {"input": 1.0, "output": 2.0, "cacheRead": 0.1, "cacheWrite": 0.0}},
        }
        merged = collect.merge_config_with_overrides(cfg, ov)
        self.assertEqual(merged["vendors"]["antigravity"]["monthlyFee"], 0)
        self.assertEqual(merged["vendors"]["antigravity"]["plan"], "Trial")
        self.assertEqual(merged["customPricing"]["models"]["gemini-helium-high"]["output"], 2.0)
        # Ensure original dict was not mutated
        self.assertEqual(cfg["vendors"]["antigravity"]["monthlyFee"], 20)

    def test_server_validate_overrides(self) -> None:
        self.assertIsNone(server._validate_overrides("bad"))
        self.assertIsNone(server._validate_overrides({"vendorOverrides": {"a": {"billing": "invalid"}}}))
        self.assertIsNone(server._validate_overrides({"modelRates": {"m": {"input": -1}}}))
        valid = server._validate_overrides(
            {
                "vendorOverrides": {"antigravity": {"monthlyFee": 0, "billing": "subscription", "plan": "Trial"}},
                "modelRates": {"gemini-helium-high": {"input": 1.25, "output": 10, "cacheRead": 0.125, "cacheWrite": 0}},
            }
        )
        self.assertIsNotNone(valid)
        assert valid is not None
        self.assertEqual(valid["modelRates"]["gemini-helium-high"]["input"], 1.25)

    def test_origin_and_worktree_helpers(self) -> None:
        self.assertEqual(collect.normalize_origin_url("git@github.com:org/agent-spending.git"), "agent-spending")
        self.assertEqual(collect.normalize_origin_url("https://github.com/org/agent-spending.git"), "agent-spending")
        parent, wt = collect.extract_worktree_info("/home/u/repo/.claude/worktrees/feat-a/sub")
        self.assertEqual(parent, "/home/u/repo")
        self.assertEqual(wt, "feat-a")


class TestRemoteVendorSpecs(unittest.TestCase):
    def test_covers_all_ccusage_vendors_without_credentials(self) -> None:
        spec_vendors = {s["vendor"] for s in collect.REMOTE_VENDOR_SPECS}
        self.assertEqual(spec_vendors, set(collect.VENDOR_LABELS.keys()))
        forbidden_names = {
            "auth.json",
            "credentials.json",
            ".credentials.json",
            "oauth_creds.json",
            "models-store.json",
            "settings.json",
            "config.json",
            ".env",
        }
        for spec in collect.REMOTE_VENDOR_SPECS:
            rel = spec["remote_rel"]
            parts = set(rel.split("/"))
            self.assertFalse(parts & forbidden_names, f"unsafe path in spec: {rel}")
            self.assertEqual(spec["remote_rel"], spec["local_rel"])
            self.assertIn(rel, collect._all_remote_rels())

    def test_server_discover_specs_match_collect(self) -> None:
        expected = [(s["vendor"], s["remote_rel"]) for s in collect.REMOTE_VENDOR_SPECS]
        self.assertEqual(server.DISCOVER_SPECS, expected)


if __name__ == "__main__":
    unittest.main()
