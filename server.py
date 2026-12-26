#!/usr/bin/env python3
"""Serve the Tokentab dashboard (dist/) with an on-demand /api/refresh endpoint."""
from __future__ import annotations

import base64
import datetime
import functools
import gzip
import hmac
import http.server
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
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
    "machines": [],   # machines in the order collect.py will work through them
    "steps": {},      # machine -> step -> {status, detail, ...}: what the running (or last) sync is doing
}

PROGRESS_PREFIX = "@@tt "
_STEP_FIELDS = ("n", "of", "bytes", "files", "parsed", "appended", "asked", "total")


def apply_progress_event(state: dict, line: str) -> bool:
    """Fold one "@@tt {json}" line from collect.py into state["machines"] / state["steps"].

    Returns True if the line was a progress event (even a malformed one), so callers keep it out of the log text."""
    if not line.startswith(PROGRESS_PREFIX):
        return False
    try:
        ev = json.loads(line[len(PROGRESS_PREFIX):])
    except ValueError:
        return True
    if not isinstance(ev, dict):
        return True
    if ev.get("t") == "plan" and isinstance(ev.get("machines"), list):
        state["machines"] = [str(m)[:80] for m in ev["machines"]][:64]
        return True
    if ev.get("t") != "step":
        return True
    machine, step, status = str(ev.get("machine", ""))[:80], str(ev.get("step", ""))[:24], str(ev.get("status", ""))
    if not machine or not step or status not in ("running", "done", "warn", "error", "skipped"):
        return True
    steps = state.setdefault("steps", {}).setdefault(machine, {})
    cur = steps.setdefault(step, {})
    now = _now_iso()
    if status == "running" and cur.get("status") not in ("running",):
        cur["startedAt"] = now
    cur["status"] = status
    cur["detail"] = str(ev.get("detail", ""))[:200]
    for k in _STEP_FIELDS:
        if isinstance(ev.get(k), (int, float)):
            cur[k] = ev[k]
    if status != "running":
        cur["finishedAt"] = now
    if status == "running":
        state["progress"] = f"{machine}: {cur['detail']}"[:120] if machine != "*" else cur["detail"][:120]
    return True


CONFIG_FILE = pathlib.Path(os.environ.get("CONFIG_PATH", str(HERE / "config.json")))
OVERRIDES_FILE = pathlib.Path(os.environ.get("OVERRIDES_PATH", str(DATA_FILE.parent / "overrides.json")))
_data_gzip_cache: tuple[tuple[int, int] | None, bytes] = (None, b"")


def _accepts_gzip(header: str | None) -> bool:
    if not header:
        return False
    for part in header.split(","):
        name, _, params = part.strip().lower().partition(";")
        if name.strip() == "gzip":
            for p in params.split(";"):
                k, _, v = p.strip().partition("=")
                if k.strip() == "q":
                    try:
                        return float(v.strip()) > 0
                    except ValueError:
                        return False
            return True
    return False


def _read_data_json(want_gzip: bool) -> tuple[bytes, bool]:
    """Return data.json bytes (gzip-compressed when requested), caching the compressed copy by mtime/size."""
    global _data_gzip_cache
    if not want_gzip:
        return DATA_FILE.read_bytes(), False
    st = DATA_FILE.stat()
    sig = (st.st_mtime_ns, st.st_size)
    with _lock:
        cached_sig, cached_gz = _data_gzip_cache
        if cached_sig == sig:
            return cached_gz, True
    gz = gzip.compress(DATA_FILE.read_bytes(), compresslevel=6)
    with _lock:
        _data_gzip_cache = (sig, gz)
    return gz, True


def _empty_overrides() -> dict:
    return {"vendorOverrides": {}, "modelRates": {}}


def _validate_overrides(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    v_ov = raw.get("vendorOverrides", {})
    m_rates = raw.get("modelRates", {})
    if not isinstance(v_ov, dict) or not isinstance(m_rates, dict):
        return None
    clean_vendors: dict[str, dict] = {}
    for vid, patch in v_ov.items():
        if not isinstance(vid, str) or not isinstance(patch, dict):
            return None
        entry: dict = {}
        if "plan" in patch:
            entry["plan"] = str(patch["plan"])
        if "billing" in patch:
            if patch["billing"] not in ("subscription", "payg"):
                return None
            entry["billing"] = patch["billing"]
        if "monthlyFee" in patch:
            try:
                fee = float(patch["monthlyFee"])
            except (TypeError, ValueError):
                return None
            if fee < 0 or not (fee == fee):
                return None
            entry["monthlyFee"] = fee
        clean_vendors[vid] = entry
    clean_rates: dict[str, dict] = {}
    for model, rate in m_rates.items():
        if not isinstance(model, str) or not isinstance(rate, dict):
            return None
        entry = {}
        for field in ("input", "output", "cacheRead", "cacheWrite"):
            try:
                val = float(rate.get(field, 0) or 0)
            except (TypeError, ValueError):
                return None
            if val < 0 or not (val == val):
                return None
            entry[field] = val
        clean_rates[model] = entry
    return {"vendorOverrides": clean_vendors, "modelRates": clean_rates}


def _read_overrides() -> dict:
    if not OVERRIDES_FILE.exists():
        return _empty_overrides()
    try:
        raw = json.loads(OVERRIDES_FILE.read_text())
        validated = _validate_overrides(raw)
        if validated is not None:
            return validated
        print(f"  [warn] invalid overrides schema in {OVERRIDES_FILE}", file=sys.stderr)
    except Exception as e:
        print(f"  [warn] failed to read overrides {OVERRIDES_FILE}: {e}", file=sys.stderr)
    return _empty_overrides()


def _write_overrides(overrides: dict) -> None:
    OVERRIDES_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = OVERRIDES_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(overrides, indent=2, sort_keys=True))
    tmp.replace(OVERRIDES_FILE)

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from collect import REMOTE_VENDOR_SPECS, ssh_argv, valid_host  # noqa: E402

DISCOVER_SPECS = [(s["vendor"], s["remote_rel"]) for s in REMOTE_VENDOR_SPECS]


# ---- Request security -------------------------------------------------------------------------------------------
# Threat model: this is a single-user dashboard. By default it listens on loopback only, where the realistic attacks
# are a web page in the user's own browser (CSRF, DNS rebinding) poking the local API. If it is bound to a non-loopback
# address, a password is mandatory. See SECURITY.md.
LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}
AUTH_PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "")
EXTRA_ALLOWED_HOSTS = {h.strip().lower() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()}
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
}


def is_loopback(bind: str) -> bool:
    return bind in LOOPBACK_NAMES or bind.startswith("127.")


def _hostname_of(host_header: str) -> str:
    """Hostname part of a Host header or an Origin netloc: strips the port and IPv6 brackets."""
    h = host_header.strip().lower()
    if h.startswith("["):
        return h[1:].split("]", 1)[0]
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def host_allowed(host_header: str | None, bind: str) -> bool:
    """Defeats DNS rebinding: the Host header must name this server, not an attacker's domain pointing at 127.0.0.1."""
    if not host_header:
        return False
    name = _hostname_of(host_header)
    if name in LOOPBACK_NAMES or name in EXTRA_ALLOWED_HOSTS:
        return True
    return not is_loopback(bind) and name == bind.lower()


def origin_allowed(origin: str | None, host_header: str | None) -> bool:
    """State-changing requests must come from this very page. A missing Origin means a non-browser client (curl)."""
    if origin is None:
        return True
    parsed = urllib.parse.urlsplit(origin)
    return bool(parsed.netloc) and parsed.netloc.lower() == (host_header or "").lower()


def password_ok(auth_header: str | None, password: str) -> bool:
    if not password:
        return True
    if not auth_header or not auth_header.lower().startswith("basic "):
        return False
    try:
        supplied = base64.b64decode(auth_header[6:].strip()).decode("utf-8", "replace").partition(":")[2]
    except Exception:
        return False
    return hmac.compare_digest(supplied.encode(), password.encode())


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
                if "*" in token or "?" in token or token.endswith("-wake") or not valid_host(token):
                    continue
                hosts.add(token)
    except Exception as e:
        print(f"  [warn] failed to read ssh config {cfg}: {e}", file=sys.stderr)
    return sorted(hosts)


def _probe_host_vendors(host: str, is_local: bool = False) -> dict:
    if is_local:
        home = pathlib.Path.home()
        found = list(dict.fromkeys(vid for vid, rel in DISCOVER_SPECS if (home / rel).exists()))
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
            ssh_argv(host, 6, ps_cmd),
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode == 0 and "OS:windows" in r.stdout:
            found_rels = {ln.split("FOUND:", 1)[1].strip() for ln in r.stdout.splitlines() if ln.startswith("FOUND:")}
            vendors = list(dict.fromkeys(vid for vid, rel in DISCOVER_SPECS if rel in found_rels))
            return {"host": host, "isLocal": False, "reachable": True, "os": "windows", "vendors": vendors}
    except Exception:
        pass

    sh_checks = "; ".join(f'[ -e "$HOME/{rel}" ] && echo "FOUND:{rel}"' for rel in rels)
    try:
        r = subprocess.run(
            ssh_argv(host, 6, f'echo "OS:$(uname -s)"; ({sh_checks}) || true'),
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode == 0 and "OS:" in r.stdout:
            os_name = next((ln.split("OS:", 1)[1].strip().lower() for ln in r.stdout.splitlines() if ln.startswith("OS:")), "unix")
            found_rels = {ln.split("FOUND:", 1)[1].strip() for ln in r.stdout.splitlines() if ln.startswith("FOUND:")}
            vendors = list(dict.fromkeys(vid for vid, rel in DISCOVER_SPECS if rel in found_rels))
            return {"host": host, "isLocal": False, "reachable": True, "os": os_name, "vendors": vendors}
    except Exception:
        pass
    return {"host": host, "isLocal": False, "reachable": False, "os": "unknown", "vendors": []}


def discover_hosts_and_vendors() -> dict:
    local_name = socket.gethostname()
    configured_remotes: list[str] = []
    if CONFIG_FILE.exists():
        try:
            cfg = json.loads(CONFIG_FILE.read_text())
            if cfg.get("machines", {}).get("local", "auto") != "auto":
                local_name = cfg["machines"]["local"]
            configured_remotes = [h for h in cfg.get("machines", {}).get("remotes", []) if valid_host(h)]
        except Exception as e:
            print(f"  [warn] failed to read config {CONFIG_FILE}: {e}", file=sys.stderr)
    ssh_hosts = [h for h in _parse_ssh_config_hosts() if h != local_name]
    all_remotes = sorted((set(configured_remotes) | set(ssh_hosts)) - {local_name})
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
        env = dict(os.environ, PYTHONUNBUFFERED="1", TOKENTAB_PROGRESS="1")
        extra_path = os.environ.get("EXTRA_PATH", "")  # e.g. a node install dir, so collect.py can find npx
        if extra_path:
            env["PATH"] = f"{extra_path}{os.pathsep}{env.get('PATH', '/usr/local/bin:/usr/bin:/bin')}"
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
        err_chunks: list[str] = []
        assert proc.stdout is not None
        # Drain stderr concurrently: reading it only after stdout hits EOF can deadlock once its pipe buffer fills.
        err_thread = threading.Thread(target=lambda: err_chunks.append(proc.stderr.read() if proc.stderr else ""), daemon=True)
        err_thread.start()
        for raw_line in proc.stdout:
            ln = raw_line.strip()
            if not ln:
                continue
            with _lock:
                if apply_progress_event(_state, ln):
                    continue
            lines.append(ln)
            if not ln.startswith("Using ccusage:"):
                with _lock:
                    _state["progress"] = ln[:120]
        rc = proc.wait(timeout=600)
        err_thread.join(timeout=5)
        for pipe in (proc.stdout, proc.stderr):
            if pipe:
                pipe.close()
        stderr_out = "".join(err_chunks)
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
        _state["machines"] = []
        _state["steps"] = {}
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
    bind_host = "127.0.0.1"
    timeout = 20  # drop connections that stall mid-request (slowloris)
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".webmanifest": "application/manifest+json"}

    def _deny(self, code: int, message: str, extra: dict | None = None) -> None:
        body = json.dumps({"error": message}).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _gate(self, state_changing: bool) -> bool:
        """Host / password / Origin checks. Returns False (after replying) when the request must not proceed."""
        host = self.headers.get("Host")
        if not host_allowed(host, self.bind_host) and not (AUTH_PASSWORD and password_ok(self.headers.get("Authorization"), AUTH_PASSWORD)):
            self._deny(403, "host not allowed; set ALLOWED_HOSTS or DASHBOARD_PASSWORD")
            return False
        if not password_ok(self.headers.get("Authorization"), AUTH_PASSWORD):
            self._deny(401, "authentication required", {"WWW-Authenticate": 'Basic realm="dashboard", charset="UTF-8"'})
            return False
        if state_changing:
            if not origin_allowed(self.headers.get("Origin"), host):
                self._deny(403, "cross-origin request refused")
                return False
            if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
                self._deny(403, "cross-site request refused")
                return False
        return True

    def list_directory(self, path):  # noqa: ANN001 - never list directories
        self.send_error(404, "not found")
        return None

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
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        if self.path.split("?", 1)[0] == "/sw.js":
            self.send_header("Cache-Control", "no-cache")  # so an updated dashboard is noticed on the next visit
        if self.path.split("?", 1)[0] == "/data.json":
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self) -> None:
        if not self._gate(state_changing=False):
            return
        route = self.path.split("?", 1)[0]
        if route == "/api/status":
            with _lock:
                self._send_json(200, dict(_state))
            return
        if route == "/api/discover":
            self._send_json(200, discover_hosts_and_vendors())
            return
        if route == "/api/overrides":
            self._send_json(200, _read_overrides())
            return
        if route == "/data.json":
            if not DATA_FILE.exists():
                self._send_json(404, {"error": "data.json not generated yet"})
                return
            body, is_gz = _read_data_json(_accepts_gzip(self.headers.get("Accept-Encoding")))
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Vary", "Accept-Encoding")
            if is_gz:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def do_HEAD(self) -> None:
        if self._gate(state_changing=False):
            super().do_HEAD()

    def do_POST(self) -> None:
        if not self._gate(state_changing=True):
            return
        route = self.path.split("?", 1)[0]
        if route == "/api/refresh":
            started, snapshot = _start_refresh()
            self._send_json(202 if started else 409, snapshot)
            return
        if route == "/api/overrides":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 256_000:
                    # Read a modestly oversized body before answering: closing with it unread resets the connection,
                    # and the client may then never see the 400 (seen on macOS).
                    if 0 < length <= 1_000_000:
                        self.rfile.read(length)
                    self._send_json(400, {"error": "invalid request body size"})
                    return
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception as e:
                self._send_json(400, {"error": f"invalid JSON: {e}"})
                return
            validated = _validate_overrides(body)
            if validated is None:
                self._send_json(400, {"error": "invalid overrides payload"})
                return
            try:
                _write_overrides(validated)
            except Exception as e:
                self._send_json(500, {"error": f"failed to write overrides: {e}"})
                return
            self._send_json(200, validated)
            return
        self._send_json(404, {"error": "not found"})

    def do_DELETE(self) -> None:
        if not self._gate(state_changing=True):
            return
        route = self.path.split("?", 1)[0]
        if route == "/api/overrides":
            try:
                OVERRIDES_FILE.unlink(missing_ok=True)
            except Exception as e:
                self._send_json(500, {"error": f"failed to delete overrides: {e}"})
                return
            self._send_json(200, _empty_overrides())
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
    if not is_loopback(bind) and not AUTH_PASSWORD:
        sys.exit(
            f"Refusing to listen on {bind}: this dashboard exposes your usage data and can start SSH syncs.\n"
            "Set DASHBOARD_PASSWORD (any non-empty secret) to serve beyond loopback, or bind to 127.0.0.1."
        )
    if not DIST.is_dir():
        sys.exit(f"{DIST} not found. Build the frontend first (npm ci && npm run build), or use the Docker image.")
    directory = str(DIST)
    DashboardHandler.bind_host = bind
    handler = functools.partial(DashboardHandler, directory=directory)
    server = http.server.ThreadingHTTPServer((bind, port), handler)
    print(f"Serving {directory} on http://{bind}:{port}" + (" (password protected)" if AUTH_PASSWORD else ""))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
