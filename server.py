#!/usr/bin/env python3
"""Serve the Agent Spending dashboard (dist/) with an on-demand /api/refresh endpoint."""
from __future__ import annotations

import datetime
import functools
import http.server
import json
import os
import pathlib
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent
DIST = HERE / "dist"
COLLECT_PY = HERE / "collect.py"
DATA_FILE = pathlib.Path(os.environ.get("DIST_DATA_PATH", str(DIST / "data.json")))

_lock = threading.Lock()
_state = {
    "running": False,
    "lastStarted": None,
    "lastFinished": None,
    "lastExitCode": None,
    "progress": "",
    "lastSummary": "",
    "lastError": "",
}


CONFIG_FILE = pathlib.Path(os.environ.get("CONFIG_PATH", str(HERE / "config.json")))

DISCOVER_SPECS = [
    ("claude", ".claude/projects"),
    ("antigravity", ".gemini/antigravity-cli/brain"),
    ("gemini", ".gemini/tmp"),
    ("codex", ".codex/sessions"),
    ("copilot", ".copilot"),
    ("opencode", ".local/share/opencode"),
]


def _parse_ssh_config_hosts() -> list[str]:
    cfg = pathlib.Path.home() / ".ssh" / "config"
    if not cfg.exists():
        return []
    hosts: set[str] = set()
    try:
        for line in cfg.read_text(errors="ignore").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            m = re.match(r"^Host\s+(.+)$", s, re.IGNORECASE)
            if not m:
                continue
            for token in m.group(1).split():
                if "*" in token or "?" in token or token.endswith("-wake"):
                    continue
                hosts.add(token)
    except Exception:
        pass
    return sorted(hosts)


def _probe_host_vendors(host: str, is_local: bool = False) -> dict:
    if is_local:
        home = pathlib.Path.home()
        found = [vid for vid, rel in DISCOVER_SPECS if (home / rel).exists()]
        return {
            "host": host,
            "isLocal": True,
            "reachable": True,
            "os": sys.platform,
            "vendors": found,
        }

    # Try PowerShell (Windows) first, then POSIX shell (Linux/macOS)
    rels = [rel for _, rel in DISCOVER_SPECS]
    ps_list = ",".join("'" + r.replace("/", "\\") + "'" for r in rels)
    ps_cmd = (
        "Write-Output 'OS:windows'; "
        f"foreach ($d in @({ps_list})) {{ "
        "$p = Join-Path $env:USERPROFILE $d; "
        "if (Test-Path $p) { Write-Output ('FOUND:' + ($d -replace '\\\\','/')) } }"
    )
    try:
        r = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", host, ps_cmd],
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode == 0 and "OS:windows" in r.stdout:
            found_rels = {ln.split("FOUND:", 1)[1].strip() for ln in r.stdout.splitlines() if ln.startswith("FOUND:")}
            vendors = [vid for vid, rel in DISCOVER_SPECS if rel in found_rels]
            return {"host": host, "isLocal": False, "reachable": True, "os": "windows", "vendors": vendors}
    except Exception:
        pass

    sh_checks = "; ".join(f'[ -e "$HOME/{rel}" ] && echo "FOUND:{rel}"' for rel in rels)
    try:
        r = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", host, f'echo "OS:$(uname -s)"; ({sh_checks}) || true'],
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode == 0 and "OS:" in r.stdout:
            os_name = next((ln.split("OS:", 1)[1].strip().lower() for ln in r.stdout.splitlines() if ln.startswith("OS:")), "unix")
            found_rels = {ln.split("FOUND:", 1)[1].strip() for ln in r.stdout.splitlines() if ln.startswith("FOUND:")}
            vendors = [vid for vid, rel in DISCOVER_SPECS if rel in found_rels]
            return {"host": host, "isLocal": False, "reachable": True, "os": os_name, "vendors": vendors}
    except Exception:
        pass
    return {"host": host, "isLocal": False, "reachable": False, "os": "unknown", "vendors": []}


def discover_hosts_and_vendors() -> dict:
    local_name = os.uname().nodename
    configured_remotes: list[str] = []
    if CONFIG_FILE.exists():
        try:
            cfg = json.loads(CONFIG_FILE.read_text())
            if cfg.get("machines", {}).get("local", "auto") != "auto":
                local_name = cfg["machines"]["local"]
            configured_remotes = list(cfg.get("machines", {}).get("remotes", []))
        except Exception:
            pass
    ssh_hosts = [h for h in _parse_ssh_config_hosts() if h != local_name]
    all_remotes = sorted(set(configured_remotes) | set(ssh_hosts))
    results = [_probe_host_vendors(local_name, is_local=True)]
    if all_remotes:
        with ThreadPoolExecutor(max_workers=min(6, len(all_remotes))) as ex:
            results.extend(list(ex.map(_probe_host_vendors, all_remotes)))
    configured_set = set(configured_remotes)
    for item in results:
        item["inConfig"] = item["isLocal"] or (item["host"] in configured_set)
    return {
        "local": local_name,
        "configuredRemotes": configured_remotes,
        "hosts": results,
    }


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _run_collect() -> None:
    try:
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        node_bin = pathlib.Path.home() / ".local/share/mise/installs/node/lts/bin"
        if node_bin.is_dir():
            env["PATH"] = f"{node_bin}:{env.get('PATH', '/usr/local/bin:/usr/bin:/bin')}"
        proc = subprocess.Popen(
            [sys.executable, "-u", str(COLLECT_PY)],
            cwd=str(HERE),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        lines: list[str] = []
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            ln = raw_line.strip()
            if not ln:
                continue
            lines.append(ln)
            if not ln.startswith("Using ccusage:"):
                with _lock:
                    _state["progress"] = ln[:120]
        stderr_out = proc.stderr.read() if proc.stderr is not None else ""
        rc = proc.wait(timeout=600)
        summary = next((ln for ln in reversed(lines) if ln.startswith("Done:")), lines[-1] if lines else "")
        with _lock:
            _state["running"] = False
            _state["progress"] = ""
            _state["lastFinished"] = _now_iso()
            _state["lastExitCode"] = rc
            _state["lastSummary"] = summary
            _state["lastError"] = (stderr_out.strip()[-500:] if rc != 0 else "")
    except Exception as e:
        with _lock:
            _state["running"] = False
            _state["progress"] = ""
            _state["lastFinished"] = _now_iso()
            _state["lastExitCode"] = -1
            _state["lastError"] = str(e)


def _start_refresh() -> tuple[bool, dict]:
    with _lock:
        if _state["running"]:
            return False, dict(_state)
        _state["running"] = True
        _state["progress"] = "Starting sync…"
        _state["lastStarted"] = _now_iso()
        _state["lastError"] = ""
        snapshot = dict(_state)
    threading.Thread(target=_run_collect, daemon=True).start()
    return True, snapshot


def _daily_scheduler(target_hour: int) -> None:
    """Optional in-process daily refresh (set REFRESH_HOUR=6 in Docker; unused on host with systemd timer)."""
    while True:
        now = datetime.datetime.now().astimezone()
        nxt = now.replace(hour=target_hour, minute=0, second=0, microsecond=0)
        if nxt <= now:
            nxt += datetime.timedelta(days=1)
        time.sleep(max(1.0, (nxt - now).total_seconds()))
        _start_refresh()


class DashboardHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        # Keep systemd journal quiet on normal static polling
        if args and isinstance(args[0], str) and "/api/status" in args[0]:
            return
        super().log_message(format, *args)

    def _send_json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self) -> None:
        if self.path.split("?", 1)[0] == "/data.json":
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self) -> None:
        route = self.path.split("?", 1)[0]
        if route == "/api/status":
            with _lock:
                self._send_json(200, dict(_state))
            return
        if route == "/api/discover":
            self._send_json(200, discover_hosts_and_vendors())
            return
        if route == "/data.json":
            if not DATA_FILE.exists():
                self._send_json(404, {"error": "data.json not generated yet"})
                return
            body = DATA_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def do_POST(self) -> None:
        route = self.path.split("?", 1)[0]
        if route == "/api/refresh":
            started, snapshot = _start_refresh()
            self._send_json(202 if started else 409, snapshot)
            return
        self._send_json(404, {"error": "not found"})


def main() -> None:
    bind = os.environ.get("BIND_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8791"))
    refresh_hour = os.environ.get("REFRESH_HOUR", "").strip()
    if refresh_hour.isdigit():
        hr = int(refresh_hour)
        if 0 <= hr <= 23:
            print(f"Daily auto-refresh scheduled at {hr:02d}:00 local time")
            threading.Thread(target=_daily_scheduler, args=(hr,), daemon=True).start()
    if os.environ.get("REFRESH_ON_START", "").lower() in ("1", "true", "yes") and not DATA_FILE.exists():
        _start_refresh()
    directory = str(DIST if DIST.is_dir() else HERE)
    handler = functools.partial(DashboardHandler, directory=directory)
    server = http.server.ThreadingHTTPServer((bind, port), handler)
    print(f"Serving {directory} on http://{bind}:{port} (with /api/refresh)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
