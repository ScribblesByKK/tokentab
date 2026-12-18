#!/usr/bin/env python3
"""Serve the Agent Spending dashboard (dist/) with an on-demand /api/refresh endpoint."""
from __future__ import annotations

import datetime
import functools
import http.server
import json
import os
import pathlib
import subprocess
import sys
import threading
import time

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
    "lastSummary": "",
    "lastError": "",
}


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _run_collect() -> None:
    try:
        env = dict(os.environ)
        node_bin = pathlib.Path.home() / ".local/share/mise/installs/node/lts/bin"
        if node_bin.is_dir():
            env["PATH"] = f"{node_bin}:{env.get('PATH', '/usr/local/bin:/usr/bin:/bin')}"
        r = subprocess.run(
            [sys.executable, str(COLLECT_PY)],
            cwd=str(HERE),
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
        )
        lines = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
        summary = next((ln for ln in reversed(lines) if ln.startswith("Done:")), lines[-1] if lines else "")
        with _lock:
            _state["running"] = False
            _state["lastFinished"] = _now_iso()
            _state["lastExitCode"] = r.returncode
            _state["lastSummary"] = summary
            _state["lastError"] = (r.stderr.strip()[-500:] if r.returncode != 0 else "")
    except Exception as e:
        with _lock:
            _state["running"] = False
            _state["lastFinished"] = _now_iso()
            _state["lastExitCode"] = -1
            _state["lastError"] = str(e)


def _start_refresh() -> tuple[bool, dict]:
    with _lock:
        if _state["running"]:
            return False, dict(_state)
        _state["running"] = True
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
