"""Pure helpers in collect.py: project naming, worktree grouping, git origin URLs, pricing, config."""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import collect  # noqa: E402


class TestOriginUrls(unittest.TestCase):
    def test_every_common_remote_shape_reduces_to_the_repo_name(self) -> None:
        cases = {
            "git@github.com:acme/api.git": "api",
            "https://github.com/acme/api": "api",
            "https://github.com/acme/api.git/": "api",
            "https://dev.azure.com/org/proj/_git/repo": "repo",
            "ssh://git@host:22/a/b/c.git": "c",
            "/srv/git/local.git": "local",
            "https://example.com/a%20b/c%20d.git": "c d",
        }
        for url, want in cases.items():
            self.assertEqual(collect.normalize_origin_url(url), want, url)

    def test_blank_or_empty_urls_have_no_name(self) -> None:
        for url in ("", "   ", "\n", "https://host/", None):
            self.assertIsNone(collect.normalize_origin_url(url or ""), url)


class TestPaths(unittest.TestCase):
    def test_clean_path_str(self) -> None:
        self.assertEqual(collect.clean_path_str("file:///home/me/x/"), "/home/me/x")
        self.assertEqual(collect.clean_path_str("file:///C:/Users/me/proj"), "C:/Users/me/proj")
        self.assertEqual(collect.clean_path_str("file:///home/a%20b"), "/home/a b")
        self.assertEqual(collect.clean_path_str("C:\\Users\\me\\proj\\"), "C:\\Users\\me\\proj")
        self.assertEqual(collect.clean_path_str("/"), "/")
        self.assertEqual(collect.clean_path_str("  x  "), "x")
        self.assertEqual(collect.clean_path_str(""), "")
        self.assertEqual(collect.clean_path_str(None), "")  # type: ignore[arg-type]

    def test_worktree_paths_are_split_from_their_repository(self) -> None:
        cases = {
            "/w/api/.claude/worktrees/ab12/src": ("/w/api", "ab12"),
            "/w/api/.worktrees/feat": ("/w/api", "feat"),
            "/w/api/worktrees/q/a/b": ("/w/api", "q"),
            "/w/api/.seed-worktree/x": ("/w/api", ".seed-worktree"),
            "C:\\w\\api\\.claude\\worktrees\\zz": ("C:/w/api", "zz"),
            "/w/api": ("/w/api", None),
            "": ("", None),
        }
        for cwd, want in cases.items():
            self.assertEqual(collect.extract_worktree_info(cwd), want, cwd)

    def test_fallback_names_skip_home_scratch_and_system_directories(self) -> None:
        aliases = {"api": "API"}
        cases = {
            "/home/me/code/api": "API",
            "/home/me/code/web": "web",
            "/home/me": "(no project)",
            "/home": "(no project)",
            "/": "(no project)",
            "": "(no project)",
            "/Users/me": "(no project)",
            "C:/Users/me": "(no project)",
            "C:": "(no project)",
            "C:/Windows/System32": "(no project)",
            "/x/scratch-workspaces/abc": "(scratch)",
            "/x/claude-scratchpad": "(scratch)",
            "/w/api/.claude/worktrees/ab12": "API",
        }
        for cwd, want in cases.items():
            self.assertEqual(collect.fallback_project_from_cwd(cwd, aliases), want, cwd)

    def test_pretty_project_undoes_claudes_directory_mangling(self) -> None:
        cases = {
            "-home-kumar-workspace-ClaudeSpending": "ClaudeSpending",
            "home-me-thing": "thing",
            "plain": "plain",
            "": "(no project)",
            "-": "(no project)",
            "-home": "(no project)",
            "-Users-me": "(no project)",
            "C--Windows-System32": "(no project)",
            "-x-scratch-workspaces-abc": "(scratch)",
            "/home/me/code/api": "api",
        }
        for raw, want in cases.items():
            self.assertEqual(collect.pretty_project(raw, {}), want, raw)
        self.assertEqual(collect.pretty_project("-home-me-workspace-api", {"api": "API"}), "API")
        self.assertEqual(collect.pretty_project("odd", {"odd": "Odd One"}), "Odd One")


class TestProjectResolution(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        p = mock.patch.object(collect, "ORIGINS_CACHE_PATH", pathlib.Path(self._tmp.name) / "o.json")
        p.start()
        self.addCleanup(p.stop)
        self.r = collect.OriginResolver("me", {"api": "API"})

    def key(self, cwd: str, machine: str = "me") -> str:
        return self.r._key(machine, cwd)

    def test_a_known_origin_names_the_project_and_records_its_worktrees(self) -> None:
        self.r.cache[self.key("/w/api")] = "git@github.com:acme/api.git"
        self.assertEqual(self.r.project_for_cwd("me", "/w/api/.claude/worktrees/ab12/src"), "API")
        self.assertEqual(self.r.worktrees_by_project["API"], {"ab12"})
        self.assertEqual(self.r.origins_by_project["API"], "git@github.com:acme/api.git")

    def test_a_subdirectory_inherits_its_ancestors_origin_on_posix_and_windows_paths(self) -> None:
        self.r.cache[self.key("/w/web")] = "https://github.com/acme/web.git"
        self.r.cache[self.key("C:\\w\\mobile")] = "https://github.com/acme/mobile.git"
        self.assertEqual(self.r.project_for_cwd("me", "/w/web/packages/ui"), "web")
        self.assertEqual(self.r.project_for_cwd("me", "C:/w/mobile/app"), "mobile")
        self.assertEqual(self.r.project_for_cwd("other", "/w/web"), "web", "falls back to the path when the machine has nothing cached")

    def test_without_an_origin_a_linked_worktree_groups_under_the_main_repository(self) -> None:
        self.r.common_dirs[self.key("/w/main")] = "/w/main/.git"
        self.r.common_dirs[self.key("/elsewhere/feature")] = "/w/main/.git"
        self.assertEqual(self.r.project_for_cwd("me", "/w/main"), "main")
        self.assertEqual(self.r.project_for_cwd("me", "/elsewhere/feature"), "main")
        self.assertEqual(self.r.worktree_for_cwd("me", "/elsewhere/feature"), "feature")
        self.assertIsNone(self.r.worktree_for_cwd("me", "/w/main"))

    def test_with_no_git_information_the_path_decides(self) -> None:
        self.assertEqual(self.r.project_for_cwd("me", "/w/plain/tool"), "tool")
        self.assertEqual(self.r.project_for_cwd("me", "/w/plain/tool", fallback_name="Given"), "Given")
        self.assertEqual(self.r.project_for_cwd("me", "/w/plain/.claude/worktrees/x/sub"), "plain")
        self.assertEqual(self.r.worktrees_by_project["plain"], {"x"})
        self.assertEqual(self.r.project_for_cwd("me", ""), "(no project)")

    def test_an_alias_can_rename_a_project_found_by_origin_or_by_repo_directory(self) -> None:
        r = collect.OriginResolver("me", {"api": "API", "git@github.com:acme/web.git": "Website"})
        r.cache[r._key("me", "/w/web")] = "git@github.com:acme/web.git"
        self.assertEqual(r.project_for_cwd("me", "/w/web"), "Website")
        r.common_dirs[r._key("me", "/w/x")] = "/srv/api/.git"
        self.assertEqual(r.project_for_cwd("me", "/w/x"), "API")

    def test_a_broken_cache_file_is_ignored_with_a_warning(self) -> None:
        (pathlib.Path(self._tmp.name) / "o.json").write_text("{nope")
        with mock.patch("sys.stderr"):
            r = collect.OriginResolver("me", {})
        self.assertEqual(r.cache, {})

    def test_a_cache_file_in_the_oldest_format_is_still_read(self) -> None:
        (pathlib.Path(self._tmp.name) / "o.json").write_text('{"me::/w/api": "git@github.com:acme/api.git"}')
        r = collect.OriginResolver("me", {})
        self.assertEqual(r.project_for_cwd("me", "/w/api"), "api")


class TestPricingAndTime(unittest.TestCase):
    PRICING = {"models": {"m": {"input": 1, "output": 2, "cacheRead": 3, "cacheWrite": 4}}}

    def test_custom_cost_uses_per_million_rates_and_fuzzy_names(self) -> None:
        self.assertAlmostEqual(collect.custom_cost("m", 1000, 2000, 3000, 4000, self.PRICING), 0.03)
        self.assertAlmostEqual(collect.custom_cost("claude-m-x", 1_000_000, 0, 0, 0, self.PRICING), 1.0)
        self.assertIsNone(collect.custom_cost("other", 1, 1, 1, 1, self.PRICING))
        self.assertIsNone(collect.custom_cost("m", 1, 1, 1, 1, {}))
        self.assertIsNone(collect.custom_cost("m", 1, 1, 1, 1, {"models": {"m": "junk"}}))
        self.assertIsNone(collect.custom_cost("m", 1, 1, 1, 1, {"models": {"m": {"input": "cheap"}}}))
        self.assertIsNone(collect.custom_cost("m", 1, 1, 1, 1, "not a dict"))  # type: ignore[arg-type]

    def test_strip_model_prefix_only_touches_claude(self) -> None:
        self.assertEqual(collect.strip_model_prefix("claude", "claude-sonnet-4"), "sonnet-4")
        self.assertEqual(collect.strip_model_prefix("claude", "gpt-5"), "gpt-5")
        self.assertEqual(collect.strip_model_prefix("codex", "claude-x"), "claude-x")

    def test_timestamps_without_a_zone_are_taken_as_utc(self) -> None:
        utc = datetime.timezone.utc
        self.assertEqual(collect.parse_iso_local("2026-01-01T10:00:00Z").astimezone(utc).hour, 10)
        self.assertEqual(collect.parse_iso_local("2026-01-01T10:00:00+05:30").astimezone(utc).hour, 4)
        self.assertEqual(collect.parse_iso_local("2026-01-01T10:00:00").astimezone(utc).hour, 10)
        for bad in ("garbage", "", None):
            self.assertIsNone(collect.parse_iso_local(bad))


class TestConfig(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = pathlib.Path(self._tmp.name)

    def patched(self, config: pathlib.Path, overrides: pathlib.Path):
        return mock.patch.multiple(collect, CONFIG_PATH=config, OVERRIDES_PATH=overrides)

    def test_overrides_file_variants(self) -> None:
        empty = {"vendorOverrides": {}, "modelRates": {}}
        self.assertEqual(collect.load_overrides(self.dir / "missing.json"), empty)
        bad = self.dir / "bad.json"
        bad.write_text("{nope")
        with mock.patch("sys.stderr"):
            self.assertEqual(collect.load_overrides(bad), empty)
        wrongshape = self.dir / "ws.json"
        wrongshape.write_text(json.dumps({"vendorOverrides": [], "modelRates": "x"}))
        self.assertEqual(collect.load_overrides(wrongshape), empty)
        arr = self.dir / "arr.json"
        arr.write_text("[]")
        self.assertEqual(collect.load_overrides(arr), empty)
        ok = self.dir / "ok.json"
        ok.write_text(json.dumps({"vendorOverrides": {"claude": {"monthlyFee": 5}}, "modelRates": {"m": {"input": 1}}}))
        self.assertEqual(collect.load_overrides(ok)["vendorOverrides"], {"claude": {"monthlyFee": 5}})

    def test_overrides_are_merged_over_the_config_without_mutating_it(self) -> None:
        cfg = {"vendors": {"claude": {"plan": "Pro", "monthlyFee": 20}}}
        ov = {"vendorOverrides": {"claude": {"monthlyFee": 100, "evil": 1}, "new": {"plan": "X"}, "bad": "str"},
              "modelRates": {"m": {"input": 1}, "skip": "nope"}}
        merged = collect.merge_config_with_overrides(cfg, ov)
        self.assertEqual(merged["vendors"]["claude"], {"plan": "Pro", "monthlyFee": 100})
        self.assertEqual(merged["vendors"]["new"], {"plan": "X"})
        self.assertNotIn("bad", merged["vendors"])
        self.assertEqual(merged["customPricing"]["models"], {"m": {"input": 1}})
        self.assertEqual(cfg, {"vendors": {"claude": {"plan": "Pro", "monthlyFee": 20}}})
        self.assertEqual(collect.merge_config_with_overrides(cfg, "junk")["vendors"], cfg["vendors"])  # type: ignore[arg-type]

    def test_config_falls_back_to_the_example_and_then_to_built_in_defaults(self) -> None:
        cfg_path, ov = self.dir / "config.json", self.dir / "ov.json"
        with self.patched(cfg_path, ov):
            self.assertEqual(collect.load_config()["machines"]["remotes"], [])      # example shipped next to collect.py
            with mock.patch.object(collect, "HERE", self.dir):                      # no example either
                self.assertEqual(collect.load_config()["machines"], {"local": "auto", "remotes": []})
            cfg_path.write_text(json.dumps({"machines": {"local": "x", "remotes": ["a"]}, "vendors": {}}))
            self.assertEqual(collect.load_config()["machines"]["remotes"], ["a"])

    def test_vendor_meta_uses_config_then_defaults(self) -> None:
        cfg = {"vendors": {"claude": {"label": "CC", "color": "#111111", "plan": "Max", "monthlyFee": 100, "billing": "subscription", "enabled": False}}}
        m = collect.vendor_meta("claude", cfg)
        self.assertEqual((m["label"], m["color"], m["plan"], m["monthlyFee"], m["enabled"]), ("CC", "#111111", "Max", 100, False))
        unknown = collect.vendor_meta("zzz-agent", {})
        self.assertEqual(unknown["id"], "zzz-agent")
        self.assertEqual(unknown["billing"], "payg")
        self.assertTrue(unknown["color"].startswith("#"))
        self.assertEqual(collect.vendor_meta("codex", {})["label"], "Codex CLI")


if __name__ == "__main__":
    unittest.main()
