"""The git-origin resolver asks git only about paths it has not asked about recently."""
from __future__ import annotations

import os
import json
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import collect  # noqa: E402
import fixtures  # noqa: E402


class TestOriginTTL(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = pathlib.Path(self._tmp.name)
        self.repo = fixtures.init_repo(self.base / "with-origin", "git@github.com:acme/api.git")
        self.plain = self.base / "no-origin"
        self.plain.mkdir()
        subprocess.run(["git", "init", "-q", str(self.plain)], check=True)
        p = mock.patch.object(collect, "ORIGINS_CACHE_PATH", self.base / "origins.json")
        p.start()
        self.addCleanup(p.stop)

    def resolver(self) -> collect.OriginResolver:
        return collect.OriginResolver("me", {})

    def test_known_paths_are_not_asked_again_until_a_week_has_passed(self) -> None:
        r = self.resolver()
        self.assertEqual(r.resolve_batch("me", {str(self.repo)}), (1, 1))
        self.assertEqual(r.cache[r._key("me", str(self.repo))], "git@github.com:acme/api.git")
        self.assertEqual(r.resolve_batch("me", {str(self.repo)}), (0, 1))
        r.checked[r._key("me", str(self.repo))] -= 6 * 86400
        self.assertEqual(r.resolve_batch("me", {str(self.repo)}), (0, 1))
        r.checked[r._key("me", str(self.repo))] -= 2 * 86400
        self.assertEqual(r.resolve_batch("me", {str(self.repo)}), (1, 1))

    def test_paths_without_an_origin_are_rechecked_daily(self) -> None:
        r = self.resolver()
        self.assertEqual(r.resolve_batch("me", {str(self.plain)}), (1, 1))
        self.assertIsNone(r.cache[r._key("me", str(self.plain))])
        self.assertEqual(r.resolve_batch("me", {str(self.plain)}), (0, 1))
        subprocess.run(["git", "-C", str(self.plain), "remote", "add", "origin", "git@github.com:acme/new.git"], check=True)
        r.checked[r._key("me", str(self.plain))] -= 2 * 86400
        self.assertEqual(r.resolve_batch("me", {str(self.plain)}), (1, 1))
        self.assertEqual(r.cache[r._key("me", str(self.plain))], "git@github.com:acme/new.git")

    def test_only_new_paths_in_a_mixed_batch_are_asked(self) -> None:
        r = self.resolver()
        r.resolve_batch("me", {str(self.repo)})
        self.assertEqual(r.resolve_batch("me", {str(self.repo), str(self.plain)}), (1, 2))

    def test_the_memory_survives_a_restart(self) -> None:
        r = self.resolver()
        r.resolve_batch("me", {str(self.repo)})
        r.save()
        again = self.resolver()
        self.assertEqual(again.resolve_batch("me", {str(self.repo)}), (0, 1))
        self.assertEqual(again.cache, r.cache)

    def test_a_legacy_cache_file_without_timestamps_is_asked_once_then_remembered(self) -> None:
        (self.base / "origins.json").write_text(json.dumps({"origins": {f"me::{self.repo}": "old"}, "commonDirs": {}}))
        r = self.resolver()
        self.assertEqual(r.resolve_batch("me", {str(self.repo)}), (1, 1))
        self.assertEqual(r.resolve_batch("me", {str(self.repo)}), (0, 1))

    def test_blank_paths_are_ignored(self) -> None:
        self.assertEqual(self.resolver().resolve_batch("me", {"", "   "}), (0, 0))

    def test_an_offline_host_is_not_marked_as_checked(self) -> None:
        r = self.resolver()
        self.assertEqual(r.resolve_batch("far", {"/srv/app"}, host_online=False), (0, 1))
        self.assertEqual(r.checked, {})
        with mock.patch.object(r, "_resolve_remote_batch", return_value=False):
            self.assertEqual(r.resolve_batch("far", {"/srv/app"}), (0, 1))
        self.assertEqual(r.checked, {}, "a failed ssh call must be retried next time")
        with mock.patch.object(r, "_resolve_remote_batch", return_value=True) as q:
            self.assertEqual(r.resolve_batch("far", {"/srv/app"}), (1, 1))
            self.assertEqual(r.resolve_batch("far", {"/srv/app"}), (0, 1))
        self.assertEqual(q.call_count, 1)


if __name__ == "__main__":
    unittest.main()
