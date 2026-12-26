#!/usr/bin/env python3
"""Collect multi-vendor coding agent usage from local + SSH remotes and write data.json."""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import pathlib
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from usage_index import UsageIndex

HERE = pathlib.Path(__file__).resolve().parent
CACHE = pathlib.Path(os.environ.get("CACHE_DIR", str(HERE / "cache")))
ORIGINS_CACHE_PATH = CACHE / "origins.json"
CONFIG_PATH = pathlib.Path(os.environ.get("CONFIG_PATH", str(HERE / "config.json")))
PUBLIC_DATA = pathlib.Path(os.environ.get("PUBLIC_DATA_PATH", str(HERE / "public" / "data.json")))
DIST_DATA = pathlib.Path(os.environ.get("DIST_DATA_PATH", str(HERE / "dist" / "data.json")))
OVERRIDES_PATH = pathlib.Path(os.environ.get("OVERRIDES_PATH", str(PUBLIC_DATA.parent / "overrides.json")))
LEGACY_DATA_JS = HERE / "data.js"

# ---- Remote access hardening -------------------------------------------------------------------------------------
# Remote hosts are ssh_config aliases (or plain DNS names). Anything else, in particular a name starting with "-"
# (ssh option injection) or containing "/" or ".." (cache path traversal), is rejected before it reaches ssh or the disk.
HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,252}$")
SSH_HARDENING = [
    "-o", "BatchMode=yes",            # never prompt; fail instead
    "-o", "ForwardAgent=no",          # the collector never needs the agent on the remote side
    "-o", "ClearAllForwardings=yes",  # ignore any LocalForward/RemoteForward from ssh_config
    "-o", "PermitLocalCommand=no",
]
CCUSAGE_VERSION = os.environ.get("CCUSAGE_VERSION", "20.1.4")  # pinned: never run "latest" unattended


def valid_host(host: object) -> bool:
    return isinstance(host, str) and bool(HOST_RE.match(host)) and ".." not in host


def ssh_argv(host: str, timeout: int, remote_cmd: str) -> list[str]:
    if not valid_host(host):
        raise ValueError(f"invalid host name: {host!r}")
    return ["ssh", *SSH_HARDENING, "-o", f"ConnectTimeout={timeout}", "--", host, remote_cmd]


def scp_argv(host: str, timeout: int, remote_path: str, dest: str, recursive: bool = False) -> list[str]:
    if not valid_host(host):
        raise ValueError(f"invalid host name: {host!r}")
    return ["scp", *(["-r"] if recursive else []), "-q", *SSH_HARDENING, "-o", f"ConnectTimeout={timeout}",
            "--", f"{host}:{remote_path}", dest]


# ---- Progress ----------------------------------------------------------------------------------------------------
# When the dashboard server starts a sync it sets TOKENTAB_PROGRESS=1 and reads these lines from stdout to show what is
# happening on each machine. On the command line nothing extra is printed.
class Progress:
    PREFIX = "@@tt "

    def __init__(self) -> None:
        self.lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return os.environ.get("TOKENTAB_PROGRESS") == "1"

    def emit(self, **event) -> None:
        if not self.enabled:
            return
        with self.lock:
            print(self.PREFIX + json.dumps(event, separators=(",", ":")), flush=True)

    def plan(self, machines: list[str]) -> None:
        self.emit(t="plan", machines=machines)

    def step(self, machine: str, step: str, status: str, detail: str = "", **extra) -> None:
        """status: running | done | warn | error | skipped"""
        self.emit(t="step", machine=machine, step=step, status=status, detail=detail, **extra)


PROGRESS = Progress()
LAST_SYNC: dict[str, dict] = {}     # host -> what the last sync transferred (shown in the dashboard's machine list)
LAST_INDEX: dict[str, dict] = {}    # machine -> what the last run had to read


def describe_index(st: dict) -> str:
    if not st.get("parsed") and not st.get("appended"):
        return f"No new log data ({plural(st.get('files', 0), 'log')} checked)"
    bits = []
    if st["parsed"]:
        bits.append(f"{st['parsed']:,} new log{'s' if st['parsed'] != 1 else ''}")
    if st["appended"]:
        bits.append(f"{st['appended']:,} grown")
    return ", ".join(bits) + f" · {human_bytes(st['bytes'])} read"


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


def plural(n: int, word: str) -> str:
    return f"{n:,} {word}" if n == 1 else f"{n:,} {word}s"


# ---- Safe remote pull --------------------------------------------------------------------------------------------
# "scp -r" follows symlinks on the remote (a link to ~/.ssh or a loop fills the disk and copies secrets into the cache),
# so directories are pulled as a tar stream (symlinks stay symlinks) and unpacked by hand: regular files and
# directories only, sanitised names, a hard byte/file cap, a deadline, and no credential-looking files.
PULL_MAX_BYTES = int(float(os.environ.get("PULL_MAX_MB", "2048")) * 1024 * 1024)
PULL_MAX_FILES = 500_000
PULL_TIMEOUT_S = 600
SECRET_NAME_RE = re.compile(
    r"(^auth[^/]*\.json$|credential|oauth|secret|token|\.pem$|\.key$|\.p12$|\.pfx$|^id_(rsa|dsa|ecdsa|ed25519)|^\.env|^\.netrc$)",
    re.IGNORECASE,
)
SECRET_DIR_NAMES = {".ssh", ".gnupg", ".aws", ".kube"}


class PullError(Exception):
    pass


def safe_member_parts(name: str) -> list[str] | None:
    """Split a tar member name into safe path components, or None if it is absolute, escapes, or is malformed."""
    n = name.replace("\\", "/")
    while n.startswith("./"):
        n = n[2:]
    n = n.rstrip("/")
    if not n or n == "." or "\x00" in n or n.startswith("/") or re.match(r"^[A-Za-z]:", n):
        return None
    parts = n.split("/")
    if len(parts) > 64 or any(p in ("", ".", "..") or len(p) > 255 for p in parts):
        return None
    return parts


def is_secret_path(parts: list[str]) -> bool:
    return any(p.lower() in SECRET_DIR_NAMES for p in parts[:-1]) or bool(SECRET_NAME_RE.search(parts[-1]))


class _CappedReader:
    """File-like wrapper that aborts the stream when it exceeds the byte cap or the deadline."""

    def __init__(self, raw, max_bytes: int, deadline: float):
        self.raw, self.max_bytes, self.deadline, self.count = raw, max_bytes, deadline, 0

    def read(self, n: int = -1) -> bytes:
        if time.monotonic() > self.deadline:
            raise PullError("timed out")
        data = self.raw.read(n if n and n > 0 else 1 << 20)
        self.count += len(data)
        if self.count > self.max_bytes:
            raise PullError(f"exceeded the {self.max_bytes // (1024 * 1024)} MB pull limit")
        return data


def unpack_tar_stream(stream, dest: pathlib.Path, max_bytes: int | None = None, max_files: int | None = None,
                      timeout_s: float | None = None, written: dict | None = None) -> dict:
    """Unpack a tar stream into dest. Only regular files and directories are created; returns counters.

    Each file is written to a temporary name and renamed into place, so an interrupted pull never leaves a torn file.
    `written` (if given) is filled as files land: relative posix path -> size, so a caller can keep its record of what
    it holds even when the stream dies half way."""
    max_bytes = PULL_MAX_BYTES if max_bytes is None else max_bytes   # read at call time so PULL_MAX_MB / tests can change it
    max_files = PULL_MAX_FILES if max_files is None else max_files
    timeout_s = PULL_TIMEOUT_S if timeout_s is None else timeout_s
    stats = {"files": 0, "bytes": 0, "skipped_links": 0, "skipped_secret": 0}
    reader = _CappedReader(stream, max_bytes, time.monotonic() + timeout_s)
    dest.mkdir(parents=True, exist_ok=True)
    try:
        tf = tarfile.open(fileobj=reader, mode="r|")
    except tarfile.TarError as e:
        raise PullError(f"not a tar stream: {e}") from e
    with tf:
        for m in tf:
            parts = safe_member_parts(m.name)
            if parts is None:
                continue
            if parts[-1].startswith("._"):  # macOS AppleDouble metadata
                continue
            if not (m.isreg() or m.isdir()):
                stats["skipped_links"] += 1
                continue
            if is_secret_path(parts):
                stats["skipped_secret"] += 1
                continue
            target = dest.joinpath(*parts)
            try:
                if m.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if stats["files"] >= max_files:
                    raise PullError("too many files")
                if m.size > max_bytes - reader.count:  # the header already tells us it cannot fit: refuse before writing
                    raise PullError(f"file larger than the {max_bytes // (1024 * 1024)} MB pull limit")
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(m)
                if src is None:
                    continue
                part = target.with_name(target.name + ".part")
                try:
                    with src, open(part, "wb") as out:
                        shutil.copyfileobj(src, out, 1 << 20)
                    os.replace(part, target)
                    try:
                        os.utime(target, (m.mtime, m.mtime))   # keep the host's modification time
                    except OSError:
                        pass
                finally:
                    part.unlink(missing_ok=True)
                stats["files"] += 1
                stats["bytes"] += m.size
                if written is not None:
                    written["/".join(parts)] = m.size
            except (FileExistsError, NotADirectoryError, IsADirectoryError):
                continue  # conflicting names in a hostile archive: keep the first
            except OSError as e:
                if getattr(e, "errno", None) in (28, 122):  # ENOSPC / EDQUOT
                    raise PullError("local disk full") from e
                continue
    return stats


def remote_tar_command(rel: str, windows: bool, names_on_stdin: bool = False) -> str:
    """Remote command that writes a tar stream of a directory (or, with names_on_stdin, of just the listed files)."""
    t = " -T -" if names_on_stdin else " ."
    if windows:
        return f'tar -C "$env:USERPROFILE\\{rel.replace("/", chr(92))}" -cf -{t}'
    return f'COPYFILE_DISABLE=1 tar -C "$HOME/{rel}" -cf -{t} 2>/dev/null'


def pull_tree(host: str, rel: str, dest: pathlib.Path, windows: bool, names: list[str] | None = None,
              written: dict | None = None, max_bytes: int | None = None) -> tuple[bool, str, dict]:
    """Pull a remote directory (or just `names` inside it) into dest. Returns (ok, error message, stats)."""
    stdin = subprocess.PIPE if names is not None else subprocess.DEVNULL
    proc = subprocess.Popen(ssh_argv(host, 15, remote_tar_command(rel, windows, names is not None)),
                            stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    stats: dict = {}
    feeder = None
    try:
        if names is not None:
            payload = ("\n".join(names) + "\n").encode("utf-8")

            def feed() -> None:
                try:
                    assert proc.stdin is not None
                    proc.stdin.write(payload)
                    proc.stdin.close()
                except OSError:
                    pass
            feeder = threading.Thread(target=feed, daemon=True)
            feeder.start()
        assert proc.stdout is not None
        stats = unpack_tar_stream(proc.stdout, dest, max_bytes=max_bytes, written=written)
        # drain so ssh can exit, then judge: tar exits 1 when a log grew while being read, which is fine.
        proc.stdout.read()
        rc = proc.wait(timeout=30)
        if rc not in (0, 1) and stats["files"] == 0 and (names is None or names):
            return False, f"remote tar exited {rc}", stats
        return True, "", stats
    except PullError as e:
        msg = str(e)
        if msg.startswith("not a tar stream"):   # say why the host sent nothing useful, if it exited with an error
            try:
                rc = proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                rc = None
            if rc not in (None, 0, 1):
                msg = f"remote tar exited {rc}"
        return False, msg, stats
    except (tarfile.TarError, EOFError, OSError, subprocess.TimeoutExpired) as e:
        return False, f"{type(e).__name__}: {e}", stats
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        if proc.stdout:
            proc.stdout.close()


TAIL_OVERLAP = 4096               # bytes re-read before the append point to prove the file was only appended to
TAIL_MIN_SIZE = 256 * 1024        # below this a changed file is simply re-pulled whole
TREE_PULL_MIN_FILES = 300         # more changed files than this: one whole-directory stream beats a long name list


class TailMismatch(Exception):
    """The remote file is no longer an extension of our copy (rewritten, truncated or rotated)."""


def remote_tail_command(rel: str, relpath: str, start: int, windows: bool) -> str:
    """Remote command that writes the bytes of <rel>/<relpath> from offset `start` to the end."""
    if windows:
        p = ps_quote((rel + "/" + relpath).replace("/", "\\"))
        return (
            f"$p = Join-Path $env:USERPROFILE {p}; "
            "$fs = [IO.File]::Open($p, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite); "
            f"try {{ [void]$fs.Seek({int(start)}, [IO.SeekOrigin]::Begin); $o = [Console]::OpenStandardOutput(); "
            "$fs.CopyTo($o); $o.Flush() } finally { $fs.Dispose() }"
        )
    return f'cd "$HOME" && tail -c +{int(start) + 1} -- {shlex.quote(rel + "/" + relpath)}'


def pull_tail(host: str, rel: str, relpath: str, local: pathlib.Path, windows: bool,
              max_bytes: int | None = None, timeout_s: float | None = None) -> int:
    """Append to `local` whatever the remote file gained since we last copied it. Returns the new local size.

    Re-reads TAIL_OVERLAP bytes we already hold and compares them, so a file that was rewritten instead of appended
    to raises TailMismatch (the caller then copies the whole file)."""
    max_bytes = PULL_MAX_BYTES if max_bytes is None else max_bytes
    timeout_s = PULL_TIMEOUT_S if timeout_s is None else timeout_s
    size = local.stat().st_size
    overlap = min(TAIL_OVERLAP, size)
    start = size - overlap
    proc = subprocess.Popen(ssh_argv(host, 15, remote_tail_command(rel, relpath, start, windows)),
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        assert proc.stdout is not None
        reader = _CappedReader(proc.stdout, max_bytes, time.monotonic() + timeout_s)
        head = b""
        while len(head) < overlap:
            chunk = reader.read(overlap - len(head))
            if not chunk:
                raise TailMismatch("remote file is shorter than our copy")
            head += chunk
        with open(local, "r+b") as f:
            f.seek(start)
            if f.read(overlap) != head:
                raise TailMismatch("remote file no longer starts with our copy")
            f.seek(0, os.SEEK_END)
            while True:
                chunk = reader.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        proc.wait(timeout=30)
        return local.stat().st_size
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        if proc.stdout:
            proc.stdout.close()


def pull_file(host: str, rel: str, target: pathlib.Path, timeout_s: int = 600) -> tuple[bool, str]:
    """Copy one remote file with scp, killing the transfer if it grows past the cap (e.g. a sparse file)."""
    proc = subprocess.Popen(scp_argv(host, 15, rel, str(target)), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + timeout_s
        while proc.poll() is None:
            if time.monotonic() > deadline:
                proc.kill(); proc.wait()
                return False, "timeout"
            try:
                if target.exists() and target.stat().st_size > PULL_MAX_BYTES:
                    proc.kill(); proc.wait()
                    target.unlink(missing_ok=True)
                    return False, f"file exceeds the {PULL_MAX_BYTES // (1024 * 1024)} MB pull limit"
            except OSError:
                pass
            time.sleep(0.2)
        err = (proc.stderr.read() if proc.stderr else "").strip().splitlines()
        return proc.returncode == 0, (err[-1] if err else f"exit {proc.returncode}")
    finally:
        if proc.stderr:
            proc.stderr.close()


def ps_quote(value: str) -> str:
    """Single-quote a string for PowerShell. PowerShell treats the typographic quotes as quotes too, so double them all."""
    return "'" + "".join(ch * 2 if ch in "'\u2018\u2019\u201a\u201b" else ch for ch in value) + "'"


FALLBACK_PALETTE = [
    "#06b6d4", "#ec4899", "#f97316", "#84cc16", "#a855f7",
    "#0ea5e9", "#f43f5e", "#22c55e", "#eab308", "#64748b",
]

VENDOR_LABELS = {
    "claude": "Claude Code",
    "antigravity": "Antigravity",
    "gemini": "Gemini CLI",
    "codex": "Codex CLI",
    "copilot": "GitHub Copilot",
    "opencode": "OpenCode",
    "amp": "Amp",
    "droid": "Droid",
    "codebuff": "Codebuff",
    "hermes": "Hermes",
    "pi": "pi-agent",
    "goose": "Goose",
    "kilo": "Kilo",
    "kimi": "Kimi",
    "qwen": "Qwen",
    "openclaw": "OpenClaw",
    "grok": "Grok Build",
    "zcode": "ZCode",
    "cline": "Cline",
    "dsh": "DeepSeek Harness",
}

# Safe remote paths to mirror per vendor (never sync OAuth tokens, auth.json, or credential files).
# Covers all 20 coding agent CLIs supported by ccusage 20.1.4 (matches VENDOR_LABELS).
REMOTE_VENDOR_SPECS = [
    # Claude Code
    {"vendor": "claude", "remote_rel": ".claude/projects", "local_rel": ".claude/projects", "is_dir": True},
    # Antigravity
    {"vendor": "antigravity", "remote_rel": ".gemini/antigravity-cli/brain", "local_rel": ".gemini/antigravity-cli/brain", "is_dir": True},
    {"vendor": "antigravity", "remote_rel": ".gemini/antigravity-cli/conversation_summaries.db", "local_rel": ".gemini/antigravity-cli/conversation_summaries.db", "is_dir": False, "sidecars": ["-wal", "-shm"]},
    # Codex CLI
    {"vendor": "codex", "remote_rel": ".codex/sessions", "local_rel": ".codex/sessions", "is_dir": True},
    {"vendor": "codex", "remote_rel": ".codex/archived_sessions", "local_rel": ".codex/archived_sessions", "is_dir": True},
    # Gemini CLI
    {"vendor": "gemini", "remote_rel": ".gemini/tmp", "local_rel": ".gemini/tmp", "is_dir": True},
    # OpenCode
    {"vendor": "opencode", "remote_rel": ".local/share/opencode", "local_rel": ".local/share/opencode", "is_dir": True},
    # Amp
    {"vendor": "amp", "remote_rel": ".local/share/amp/threads", "local_rel": ".local/share/amp/threads", "is_dir": True},
    # Droid
    {"vendor": "droid", "remote_rel": ".factory/sessions", "local_rel": ".factory/sessions", "is_dir": True},
    # Codebuff (skip credentials.json in ~/.config/manicode*)
    {"vendor": "codebuff", "remote_rel": ".config/manicode/projects", "local_rel": ".config/manicode/projects", "is_dir": True},
    {"vendor": "codebuff", "remote_rel": ".config/manicode-dev/projects", "local_rel": ".config/manicode-dev/projects", "is_dir": True},
    {"vendor": "codebuff", "remote_rel": ".config/manicode-staging/projects", "local_rel": ".config/manicode-staging/projects", "is_dir": True},
    # Hermes Agent
    {"vendor": "hermes", "remote_rel": ".hermes/state.db", "local_rel": ".hermes/state.db", "is_dir": False, "sidecars": ["-wal", "-shm"]},
    # pi-agent (skip auth.json and models-store.json in ~/.pi/agent)
    {"vendor": "pi", "remote_rel": ".pi/agent/sessions", "local_rel": ".pi/agent/sessions", "is_dir": True},
    # Goose
    {"vendor": "goose", "remote_rel": ".local/share/goose/sessions", "local_rel": ".local/share/goose/sessions", "is_dir": True},
    {"vendor": "goose", "remote_rel": ".local/share/Block/goose/sessions", "local_rel": ".local/share/Block/goose/sessions", "is_dir": True},
    {"vendor": "goose", "remote_rel": "Library/Application Support/goose/sessions", "local_rel": "Library/Application Support/goose/sessions", "is_dir": True},
    # Kilo
    {"vendor": "kilo", "remote_rel": ".local/share/kilo/kilo.db", "local_rel": ".local/share/kilo/kilo.db", "is_dir": False, "sidecars": ["-wal", "-shm"]},
    # GitHub Copilot CLI
    {"vendor": "copilot", "remote_rel": ".copilot/session-state", "local_rel": ".copilot/session-state", "is_dir": True},
    # Kimi (skip config.json/auth in ~/.kimi*)
    {"vendor": "kimi", "remote_rel": ".kimi/sessions", "local_rel": ".kimi/sessions", "is_dir": True},
    {"vendor": "kimi", "remote_rel": ".kimi-code/sessions", "local_rel": ".kimi-code/sessions", "is_dir": True},
    # Qwen (skip oauth_creds.json/settings.json in ~/.qwen)
    {"vendor": "qwen", "remote_rel": ".qwen/projects", "local_rel": ".qwen/projects", "is_dir": True},
    {"vendor": "qwen", "remote_rel": ".qwen/tmp", "local_rel": ".qwen/tmp", "is_dir": True},
    # OpenClaw (and legacy names)
    {"vendor": "openclaw", "remote_rel": ".openclaw/agents", "local_rel": ".openclaw/agents", "is_dir": True},
    {"vendor": "openclaw", "remote_rel": ".clawdbot/agents", "local_rel": ".clawdbot/agents", "is_dir": True},
    {"vendor": "openclaw", "remote_rel": ".moltbot/agents", "local_rel": ".moltbot/agents", "is_dir": True},
    {"vendor": "openclaw", "remote_rel": ".moldbot/agents", "local_rel": ".moldbot/agents", "is_dir": True},
    # Grok Build CLI
    {"vendor": "grok", "remote_rel": ".grok/sessions", "local_rel": ".grok/sessions", "is_dir": True},
    # ZCode
    {"vendor": "zcode", "remote_rel": ".zcode/cli/db/db.sqlite", "local_rel": ".zcode/cli/db/db.sqlite", "is_dir": False, "sidecars": ["-wal", "-shm"]},
    # Cline
    {"vendor": "cline", "remote_rel": ".cline/data/tasks", "local_rel": ".cline/data/tasks", "is_dir": True},
    {"vendor": "cline", "remote_rel": ".config/Code/User/globalStorage/saoudrizwan.claude-dev/tasks", "local_rel": ".config/Code/User/globalStorage/saoudrizwan.claude-dev/tasks", "is_dir": True},
    {"vendor": "cline", "remote_rel": ".config/Code - Insiders/User/globalStorage/saoudrizwan.claude-dev/tasks", "local_rel": ".config/Code - Insiders/User/globalStorage/saoudrizwan.claude-dev/tasks", "is_dir": True},
    {"vendor": "cline", "remote_rel": ".config/Cursor/User/globalStorage/saoudrizwan.claude-dev/tasks", "local_rel": ".config/Cursor/User/globalStorage/saoudrizwan.claude-dev/tasks", "is_dir": True},
    {"vendor": "cline", "remote_rel": "Library/Application Support/Code/User/globalStorage/saoudrizwan.claude-dev/tasks", "local_rel": "Library/Application Support/Code/User/globalStorage/saoudrizwan.claude-dev/tasks", "is_dir": True},
    {"vendor": "cline", "remote_rel": "Library/Application Support/Code - Insiders/User/globalStorage/saoudrizwan.claude-dev/tasks", "local_rel": "Library/Application Support/Code - Insiders/User/globalStorage/saoudrizwan.claude-dev/tasks", "is_dir": True},
    {"vendor": "cline", "remote_rel": "Library/Application Support/Cursor/User/globalStorage/saoudrizwan.claude-dev/tasks", "local_rel": "Library/Application Support/Cursor/User/globalStorage/saoudrizwan.claude-dev/tasks", "is_dir": True},
    {"vendor": "cline", "remote_rel": "AppData/Roaming/Code/User/globalStorage/saoudrizwan.claude-dev/tasks", "local_rel": "AppData/Roaming/Code/User/globalStorage/saoudrizwan.claude-dev/tasks", "is_dir": True},
    {"vendor": "cline", "remote_rel": "AppData/Roaming/Code - Insiders/User/globalStorage/saoudrizwan.claude-dev/tasks", "local_rel": "AppData/Roaming/Code - Insiders/User/globalStorage/saoudrizwan.claude-dev/tasks", "is_dir": True},
    {"vendor": "cline", "remote_rel": "AppData/Roaming/Cursor/User/globalStorage/saoudrizwan.claude-dev/tasks", "local_rel": "AppData/Roaming/Cursor/User/globalStorage/saoudrizwan.claude-dev/tasks", "is_dir": True},
    # DeepSeek Harness (dsh)
    {"vendor": "dsh", "remote_rel": ".dsh/sessions", "local_rel": ".dsh/sessions", "is_dir": True},
]

LOCAL_TZ = datetime.datetime.now().astimezone().tzinfo


def load_overrides(path: pathlib.Path | None = None) -> dict:
    p = path if path is not None else OVERRIDES_PATH
    if not p.exists():
        return {"vendorOverrides": {}, "modelRates": {}}
    try:
        raw = json.loads(p.read_text())
        if isinstance(raw, dict):
            return {
                "vendorOverrides": raw.get("vendorOverrides", {}) if isinstance(raw.get("vendorOverrides"), dict) else {},
                "modelRates": raw.get("modelRates", {}) if isinstance(raw.get("modelRates"), dict) else {},
            }
    except Exception as e:
        print(f"  [warn] failed to load overrides {p}: {e}", file=sys.stderr)
    return {"vendorOverrides": {}, "modelRates": {}}


def merge_config_with_overrides(cfg: dict, overrides: dict) -> dict:
    merged = json.loads(json.dumps(cfg))
    v_ov = overrides.get("vendorOverrides", {}) if isinstance(overrides, dict) else {}
    if isinstance(v_ov, dict):
        vendors = merged.setdefault("vendors", {})
        for vid, patch in v_ov.items():
            if not isinstance(patch, dict):
                continue
            target = vendors.setdefault(vid, {})
            for field in ("plan", "monthlyFee", "billing"):
                if field in patch:
                    target[field] = patch[field]
    m_rates = overrides.get("modelRates", {}) if isinstance(overrides, dict) else {}
    if isinstance(m_rates, dict) and m_rates:
        cp = merged.setdefault("customPricing", {})
        models = cp.setdefault("models", {})
        for model, rate in m_rates.items():
            if isinstance(rate, dict):
                models[model] = rate
    return merged


def load_config() -> dict:
    example = HERE / "config.example.json"
    if CONFIG_PATH.exists():
        cfg = json.loads(CONFIG_PATH.read_text())
    elif example.exists():  # first run: fall back to the shipped example (no remotes) until the user creates config.json
        cfg = json.loads(example.read_text())
    else:
        cfg = {
            "machines": {"local": "auto", "remotes": []},
            "vendors": {},
            "customPricing": {"models": {}},
            "since": None,
            "projectAliases": {},
        }
    return merge_config_with_overrides(cfg, load_overrides())


def vendor_meta(vid: str, cfg: dict) -> dict:
    configured = cfg.get("vendors", {}).get(vid, {})
    if configured.get("color"):
        color = configured["color"]
    else:
        idx = int(hashlib.md5(vid.encode()).hexdigest(), 16) % len(FALLBACK_PALETTE)
        color = FALLBACK_PALETTE[idx]
    return {
        "id": vid,
        "label": configured.get("label") or VENDOR_LABELS.get(vid, vid.replace("-", " ").title()),
        "color": color,
        "plan": configured.get("plan", "Unknown"),
        "monthlyFee": float(configured.get("monthlyFee", 0) or 0),
        "billing": configured.get("billing", "payg"),
        "enabled": bool(configured.get("enabled", True)),
    }


def normalize_origin_url(url: str) -> str | None:
    """Turn any git remote URL into the canonical repo name (without org/owner prefix)."""
    if not url:
        return None
    u = url.strip()
    if not u:
        return None
    # SCP-like SSH syntax: git@github.com:owner/repo.git
    m = re.match(r"^(?:[^@]+@)?[^:/]+:(.+)$", u)
    if m and "://" not in u:
        path = m.group(1)
    elif "://" in u:
        parsed = urllib.parse.urlparse(u)
        path = parsed.path
    else:
        path = u
    path = urllib.parse.unquote(path).strip("/")
    # Handle Azure DevOps /org/proj/_git/repo
    if "/_git/" in path:
        path = path.split("/_git/", 1)[1]
    if path.endswith(".git"):
        path = path[:-4]
    parts = [p for p in path.split("/") if p]
    return parts[-1] if parts else None


def clean_path_str(raw: str) -> str:
    """Convert file:// URI or path into a normalized filesystem path string."""
    s = (raw or "").strip()
    if s.startswith("file://"):
        parsed = urllib.parse.urlparse(s)
        s = urllib.parse.unquote(parsed.path)
        # Windows file:///C:/... -> C:/...
        if re.match(r"^/[A-Za-z]:/", s):
            s = s[1:]
    return s.rstrip("/\\") if len(s) > 3 else s


WORKTREE_PATH_RE = re.compile(r"^(.*?)/(?:\.claude/worktrees|\.worktrees|worktrees)/([^/]+)(?:/.*)?$", re.IGNORECASE)
DOT_WORKTREE_RE = re.compile(r"^(.*?)/(\.[^/]*worktree[^/]*)(?:/.*)?$", re.IGNORECASE)


def extract_worktree_info(cwd: str) -> tuple[str, str | None]:
    """Return (parent_path, worktree_name_or_None) for worktree paths."""
    s = clean_path_str(cwd).replace("\\", "/")
    if not s:
        return "", None
    m = WORKTREE_PATH_RE.match(s)
    if m:
        return m.group(1), m.group(2)
    m = DOT_WORKTREE_RE.match(s)
    if m:
        return m.group(1), m.group(2)
    return s, None


def fallback_project_from_cwd(cwd: str, aliases: dict[str, str]) -> str:
    """Fallback name when a cwd has no git origin URL (strips worktree segments to group under parent)."""
    parent, _wt = extract_worktree_info(cwd)
    s = clean_path_str(parent)
    if not s:
        return "(no project)"
    norm = s.replace("\\", "/")
    low = norm.lower()
    if "scratch-workspaces/" in low or "claude-scratchpad" in low:
        return "(scratch)"
    if (
        norm in ("/", "/home")
        or re.match(r"^/home/[^/]+$", norm)
        or re.match(r"^/users/[^/]+$", low)
        or re.match(r"^[a-z]:$", low)
        or re.match(r"^[a-z]:/users/[^/]+$", low)
        or low.startswith("c:/windows/")
    ):
        return "(no project)"
    base = norm.rstrip("/").split("/")[-1]
    return aliases.get(base, base or "(no project)")


def pretty_project(raw: str, aliases: dict[str, str]) -> str:
    """Last-resort name from mangled directory name if no cwd was found."""
    if not raw:
        return "(no project)"
    if raw in aliases:
        return aliases[raw]
    n = clean_path_str(raw)
    if "/" in n or "\\" in n:
        return fallback_project_from_cwd(n, aliases)
    low = n.lower()
    if "scratch-workspaces" in low or "claude-scratchpad" in low:
        return "(scratch)"
    if low == "c--windows-system32" or re.fullmatch(r"-+|-?(home|users)(-[^-]+)?", low):
        return "(no project)"
    n = n.lstrip("-")
    # Claude mangles /home/<user>/workspace/app into "-home-<user>-workspace-app": drop the home prefix.
    n = re.sub(r"^(?:home|users)-[^-]+-(?:workspace-)?", "", n, count=1, flags=re.IGNORECASE)
    return aliases.get(n, n or "(no project)")


class OriginResolver:
    """Resolve (machine, cwd) -> canonical project name via git origin URL or parent repo/worktree grouping."""

    def __init__(self, local_name: str, aliases: dict[str, str]):
        self.local_name = local_name
        self.aliases = aliases
        self.cache: dict[str, str | None] = {}
        self.common_dirs: dict[str, str] = {}
        self.checked: dict[str, float] = {}   # key -> when we last asked git (a git origin almost never changes)
        self.origins_by_project: dict[str, str] = {}
        self.worktrees_by_project: dict[str, set[str]] = defaultdict(set)
        if ORIGINS_CACHE_PATH.exists():
            try:
                raw = json.loads(ORIGINS_CACHE_PATH.read_text())
                if isinstance(raw, dict) and ("origins" in raw or "commonDirs" in raw):
                    self.cache = raw.get("origins", {})
                    self.common_dirs = raw.get("commonDirs", {})
                    self.checked = {k: float(v) for k, v in raw.get("checked", {}).items()}
                else:
                    self.cache = raw
            except Exception as e:
                print(f"  [warn] failed to read {ORIGINS_CACHE_PATH}: {e}", file=sys.stderr)
                self.cache = {}

    def _key(self, machine: str, cwd: str) -> str:
        return f"{machine}::{clean_path_str(cwd)}"

    def save(self) -> None:
        ORIGINS_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        ORIGINS_CACHE_PATH.write_text(
            json.dumps({"origins": self.cache, "commonDirs": self.common_dirs, "checked": self.checked}, indent=2, sort_keys=True)
        )

    def _resolve_local_batch(self, cwds: set[str]) -> None:
        for raw in sorted(cwds):
            cwd = clean_path_str(raw)
            if not cwd:
                continue
            k = self._key(self.local_name, cwd)
            p = pathlib.Path(cwd)
            # Walk up when a worktree or temp subfolder was later deleted
            while not p.exists() and p != p.parent:
                p = p.parent
            if not p.exists():
                continue
            # Avoid resolving root/home/system dirs unless they actually contain a .git
            p_str = str(p)
            if p_str in ("/", "/home") or re.match(r"^/home/[^/]+$", p_str):
                if not (p / ".git").exists():
                    self.cache[k] = None
                    continue
            try:
                r = subprocess.run(
                    ["git", "-C", p_str, "config", "--get", "remote.origin.url"],
                    capture_output=True, text=True, timeout=5,
                )
                url = r.stdout.strip() if r.returncode == 0 else ""
                self.cache[k] = url or None
                # Also resolve git-common-dir so local git worktrees without an origin group under their parent repo
                rc = subprocess.run(
                    ["git", "-C", p_str, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                    capture_output=True, text=True, timeout=5,
                )
                if rc.returncode == 0 and rc.stdout.strip():
                    self.common_dirs[k] = rc.stdout.strip()
            except Exception:
                pass

    def _resolve_remote_batch(self, host: str, cwds: set[str]) -> bool:
        """Ask the host for the git origin of each path. Returns True if the host answered."""
        paths = sorted({clean_path_str(c) for c in cwds if clean_path_str(c)})
        if not paths:
            return True
        # PowerShell batch query (Windows remotes)
        ps_items = ",".join(ps_quote(p) for p in paths)
        ps_cmd = (
            f"foreach ($p in @({ps_items})) {{ "
            f"if (Test-Path $p) {{ "
            f"$u = git -C $p config --get remote.origin.url 2>$null; "
            f"$g = git -C $p rev-parse --path-format=absolute --git-common-dir 2>$null; "
            f"Write-Output ('ORIG:' + $p + '|' + ($u -join '') + '|' + ($g -join '')) "
            f"}} }}"
        )
        ok = False
        try:
            r = subprocess.run(
                ssh_argv(host, 10, ps_cmd),
                capture_output=True, text=True, timeout=45,
            )
            if r.returncode == 0 and "ORIG:" in r.stdout:
                ok = True
                for line in r.stdout.splitlines():
                    if not line.startswith("ORIG:"):
                        continue
                    parts = line[5:].split("|")
                    if len(parts) < 2:
                        continue
                    p = parts[0]
                    u = parts[1].strip()
                    g = parts[2].strip() if len(parts) >= 3 else ""
                    self.cache[self._key(host, p)] = u or None
                    if g:
                        self.common_dirs[self._key(host, p)] = g
        except Exception:
            pass
        if ok:
            return True
        # POSIX shell fallback (Linux/macOS remotes)
        sh_parts = []
        for p in paths:
            qp = "'" + p.replace("'", "'\\''") + "'"
            sh_parts.append(
                f'if [ -d {qp} ]; then u=$(git -C {qp} config --get remote.origin.url 2>/dev/null || true); g=$(git -C {qp} rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true); printf "ORIG:%s|%s|%s\\n" {qp} "$u" "$g"; fi'
            )
        try:
            r = subprocess.run(
                ssh_argv(host, 10, "; ".join(sh_parts)),
                capture_output=True, text=True, timeout=45,
            )
            if r.returncode == 0:
                for line in r.stdout.splitlines():
                    if line.startswith("ORIG:") and "|" in line[5:]:
                        parts = line[5:].split("|")
                        p = parts[0]
                        u = parts[1].strip() if len(parts) >= 2 else ""
                        g = parts[2].strip() if len(parts) >= 3 else ""
                        self.cache[self._key(host, p)] = u or None
                        if g:
                            self.common_dirs[self._key(host, p)] = g
                return True
        except Exception:
            pass
        return False

    # A path with a known origin is re-asked weekly; one without (or one that has vanished) daily, in case a remote was added.
    TTL_KNOWN_S = 7 * 86400
    TTL_UNKNOWN_S = 86400

    def _stale(self, machine: str, cwd: str, now: float) -> bool:
        k = self._key(machine, cwd)
        at = self.checked.get(k)
        if at is None:
            return True
        return now - at > (self.TTL_KNOWN_S if self.cache.get(k) else self.TTL_UNKNOWN_S)

    def resolve_batch(self, machine: str, cwds: set[str], host_online: bool = True) -> tuple[int, int]:
        """Resolve git origins for paths we have not asked about recently; the rest come from the cache.

        Returns (paths asked about just now, paths considered)."""
        now = time.time()
        known = {c for c in cwds if clean_path_str(c)}
        todo = {c for c in known if self._stale(machine, c, now)}
        if not todo:
            return 0, len(known)
        if machine == self.local_name:
            self._resolve_local_batch(todo)
        elif host_online:
            if not self._resolve_remote_batch(machine, todo):
                return 0, len(known)
        else:
            return 0, len(known)
        for c in todo:
            self.checked[self._key(machine, c)] = now
        return len(todo), len(known)

    def _lookup_cached(self, store: dict, machine: str, cwd: str):
        c = clean_path_str(cwd)
        if not c:
            return None
        val = store.get(self._key(machine, c))
        if val:
            return val
        norm = c.replace("\\", "/")
        parts = norm.split("/")
        for i in range(len(parts) - 1, 1, -1):
            anc = "/".join(parts[:i])
            if store.get(self._key(machine, anc)):
                return store[self._key(machine, anc)]
            anc_bs = anc.replace("/", "\\")
            if store.get(self._key(machine, anc_bs)):
                return store[self._key(machine, anc_bs)]
        return None

    def worktree_for_cwd(self, machine: str, cwd: str) -> str | None:
        parent, wt = extract_worktree_info(cwd)
        if wt:
            return wt
        gdir = self._lookup_cached(self.common_dirs, machine, cwd)
        if gdir:
            gnorm = gdir.replace("\\", "/").rstrip("/")
            if gnorm.endswith("/.git"):
                repo_root = gnorm[:-5]
                cnorm = clean_path_str(parent).replace("\\", "/")
                if cnorm.startswith(repo_root) and cnorm != repo_root:
                    rel = cnorm[len(repo_root) + 1:].split("/")[0]
                    if rel.startswith(".") and "worktree" in rel.lower():
                        return rel
                elif cnorm and not cnorm.startswith(repo_root):
                    # Linked sibling git worktree outside main repo dir
                    return cnorm.split("/")[-1]
        return None

    def project_for_cwd(self, machine: str, cwd: str, fallback_name: str | None = None) -> str:
        c = clean_path_str(cwd)
        wt = self.worktree_for_cwd(machine, c)
        url = self._lookup_cached(self.cache, machine, c)
        if url:
            canon = normalize_origin_url(url)
            if canon:
                name = self.aliases.get(canon, self.aliases.get(url, canon))
                self.origins_by_project.setdefault(name, url)
                if wt:
                    self.worktrees_by_project[name].add(wt)
                return name
        # Local git repo / linked worktree with no origin: group by parent repo directory name from --git-common-dir
        gdir = self._lookup_cached(self.common_dirs, machine, c)
        if gdir:
            gnorm = gdir.replace("\\", "/").rstrip("/")
            if gnorm.endswith("/.git"):
                repo_root = gnorm[:-5]
                repo_name = repo_root.split("/")[-1]
                if repo_name:
                    name = self.aliases.get(repo_name, repo_name)
                    if wt:
                        self.worktrees_by_project[name].add(wt)
                    return name
        # Non-git path worktree fallback (e.g., <parent>/.claude/worktrees/<wt> or <parent>/.seed-worktree)
        parent, path_wt = extract_worktree_info(c)
        if path_wt:
            parent_name = fallback_project_from_cwd(parent, self.aliases)
            if parent_name and parent_name not in ("(no project)", "(scratch)"):
                self.worktrees_by_project[parent_name].add(path_wt)
                return parent_name
        if fallback_name:
            return fallback_name
        return fallback_project_from_cwd(c, self.aliases)


def strip_model_prefix(vendor: str, model: str) -> str:
    if vendor == "claude" and model.startswith("claude-"):
        return model[len("claude-"):]
    return model


def custom_cost(model: str, inp: int, out: int, cache_read: int, cache_write: int, pricing: dict) -> float | None:
    models = pricing.get("models", {}) if isinstance(pricing, dict) else {}
    rate = models.get(model)
    if not rate:
        for k, v in models.items():
            if k in model or model in k:
                rate = v
                break
    if not isinstance(rate, dict) or not rate:   # a hand-edited config must not take the whole collection down
        return None
    try:
        cost = (
            inp * float(rate.get("input", 0))
            + out * float(rate.get("output", 0))
            + cache_read * float(rate.get("cacheRead", 0))
            + cache_write * float(rate.get("cacheWrite", 0))
        ) / 1_000_000.0
    except (TypeError, ValueError):
        return None
    return round(cost, 6)


def resolve_ccusage_bin() -> list[str]:
    """Resolve the standalone ccusage binary (PATH first, then cached npx binary)."""
    on_path = shutil.which("ccusage")
    if on_path:
        return [on_path]
    home = pathlib.Path.home()
    candidates = sorted(
        home.glob(".npm/_npx/*/node_modules/@ccusage/ccusage-*/bin/ccusage"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return [str(c)]
    # Warm the npx cache once if missing.
    subprocess.run(["npx", "-y", f"ccusage@{CCUSAGE_VERSION}", "--version"], capture_output=True, text=True, timeout=120)
    candidates = sorted(
        home.glob(".npm/_npx/*/node_modules/@ccusage/ccusage-*/bin/ccusage"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return [str(c)]
    return ["npx", "-y", f"ccusage@{CCUSAGE_VERSION}"]


def run_ccusage(ccbin: list[str], args: list[str], fake_home: pathlib.Path | None = None) -> dict:
    env = dict(os.environ, NO_COLOR="1", CCUSAGE_TELEMETRY_DISABLED="1")
    if fake_home is not None:
        env["HOME"] = str(fake_home)
    cmd = ccbin + args
    try:
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=300)
        if not r.stdout.strip():
            return {}
        return json.loads(r.stdout)
    except Exception as e:
        print(f"  [warn] ccusage {' '.join(args)} failed: {e}", file=sys.stderr)
        return {}


def _all_remote_rels() -> list[str]:
    rels: list[str] = []
    for s in REMOTE_VENDOR_SPECS:
        rels.append(s["remote_rel"])
        for suffix in s.get("sidecars", ()):
            rels.append(s["remote_rel"] + suffix)
    return rels


def _posix_listing_script(dirs: list[str], files: list[str]) -> str:
    q = " ".join(shlex.quote(r) for r in dirs)
    f = " ".join(shlex.quote(r) for r in files)
    return (
        "if stat -c %s / >/dev/null 2>&1; then "
        "lsf() { find . -type f -exec stat -c '%s %Y %n' {} +; }; one() { stat -c '%s %Y' \"$1\"; }; "
        "else lsf() { find . -type f -exec stat -f '%z %m %N' {} +; }; one() { stat -f '%z %m' \"$1\"; }; fi; "
        f'for r in {q}; do d="$HOME/$r"; if [ -d "$d" ]; then printf \'D %s\\n\' "$r"; (cd "$d" && lsf 2>/dev/null); fi; done; '
        f'for r in {f}; do d="$HOME/$r"; if [ -f "$d" ]; then s=$(one "$d" 2>/dev/null) && printf \'S %s %s\\n\' "$s" "$r"; fi; done; true'
    )


def _powershell_listing_script(dirs: list[str], files: list[str]) -> str:
    dl = ",".join(ps_quote(r.replace("/", "\\")) for r in dirs)
    fl = ",".join(ps_quote(r.replace("/", "\\")) for r in files)
    # Walk by hand and never enter a reparse point (symlink/junction): Get-ChildItem -Recurse would follow them.
    return (
        "$ErrorActionPreference = 'SilentlyContinue'; [Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        "function W($d, $pre) { foreach ($i in Get-ChildItem -LiteralPath $d -Force) { "
        "if ($i.Attributes -band 1024) { continue }; "
        "if ($i.PSIsContainer) { W $i.FullName ($pre + $i.Name + '/') } "
        "else { $m = ([DateTimeOffset]$i.LastWriteTimeUtc).ToUnixTimeSeconds(); "
        "Write-Output ('{0} {1} ./{2}{3}' -f $i.Length, $m, $pre, $i.Name) } } }; "
        f"foreach ($r in @({dl})) {{ $p = Join-Path $env:USERPROFILE $r; "
        "if (Test-Path -LiteralPath $p -PathType Container) { Write-Output ('D ' + ($r -replace '\\\\', '/')); W $p '' } }; "
        f"foreach ($r in @({fl})) {{ $p = Join-Path $env:USERPROFILE $r; "
        "if (Test-Path -LiteralPath $p -PathType Leaf) { $i = Get-Item -LiteralPath $p -Force; "
        "$m = ([DateTimeOffset]$i.LastWriteTimeUtc).ToUnixTimeSeconds(); "
        "Write-Output ('S {0} {1} {2}' -f $i.Length, $m, ($r -replace '\\\\', '/')) } }; exit 0"
    )


def parse_listing(text: str) -> dict:
    """Parse the output of the listing scripts into {"dirs": {rel: {relpath: (size, mtime)}}, "files": {rel: (size, mtime)}}.

    Anything that is not a well-formed line, or names a path we would refuse to unpack, is dropped."""
    dirs: dict[str, dict[str, tuple[int, int]]] = {}
    files: dict[str, tuple[int, int]] = {}
    cur: dict[str, tuple[int, int]] | None = None
    for line in text.splitlines():
        line = line.rstrip("\r")
        if line.startswith("D "):
            cur = dirs.setdefault(line[2:], {})
        elif line.startswith("S "):
            bits = line[2:].split(" ", 2)
            if len(bits) == 3 and bits[0].isdigit() and bits[1].isdigit():
                files[bits[2]] = (int(bits[0]), int(bits[1]))
        elif cur is not None and line[:1].isdigit():
            bits = line.split(" ", 2)
            if len(bits) != 3 or not bits[1].isdigit():
                continue
            parts = safe_member_parts(bits[2])
            if parts is None or parts[-1].startswith("._") or is_secret_path(parts):
                continue
            cur["/".join(parts)] = (int(bits[0]), int(bits[1]))
    return {"dirs": dirs, "files": files}


def list_remote(host: str) -> tuple[bool, dict, bool]:
    """List every known agent directory/file on host with size and mtime. Returns (reachable, listing, host is Windows)."""
    dirs = [s["remote_rel"] for s in REMOTE_VENDOR_SPECS if s["is_dir"]]
    files = [s["remote_rel"] + sfx for s in REMOTE_VENDOR_SPECS if not s["is_dir"] for sfx in ("",) + tuple(s.get("sidecars", ()))]
    try:
        r = subprocess.run(ssh_argv(host, 12, _powershell_listing_script(dirs, files)), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        if r.returncode == 0 and (r.stdout.strip() or not r.stderr.strip()):
            return True, parse_listing(r.stdout), True
    except subprocess.TimeoutExpired:
        return False, {"dirs": {}, "files": {}}, False
    except Exception:
        pass
    # POSIX (Linux/macOS). Wrapped in sh -c so a fish/csh login shell on the remote cannot choke on the syntax.
    try:
        r = subprocess.run(ssh_argv(host, 12, "sh -c " + shlex.quote(_posix_listing_script(dirs, files))),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        if r.returncode == 0:
            return True, parse_listing(r.stdout), False
    except Exception:
        pass
    return False, {"dirs": {}, "files": {}}, False


SYNC_STATE_REL = pathlib.Path(".tokentab") / "sync-state.json"


def load_sync_state(dest: pathlib.Path) -> dict:
    """What we hold from a host, as recorded after the last sync. Anything unreadable or oddly shaped means "nothing"."""
    try:
        raw = json.loads((dest / SYNC_STATE_REL).read_text())
        if (isinstance(raw, dict) and raw.get("v") == 1 and isinstance(raw.get("dirs"), dict) and isinstance(raw.get("files"), dict)
                and all(isinstance(d, dict) for d in raw["dirs"].values())):
            return raw
    except Exception:
        pass
    return {"v": 1, "dirs": {}, "files": {}}


def save_sync_state(dest: pathlib.Path, state: dict) -> None:
    p = dest / SYNC_STATE_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".part")
    tmp.write_text(json.dumps(state, separators=(",", ":")))
    os.replace(tmp, p)


def plan_dir_sync(listing: dict[str, tuple[int, int]], held: dict[str, list[int]], root: pathlib.Path) -> tuple[list[str], list[str]]:
    """Decide what to fetch for one directory. Returns (whole files, files to extend by their tail).

    A file is skipped when we already hold it at the same size and mtime. A large .jsonl that only grew is extended;
    anything else that differs (or that we no longer hold on disk) is fetched whole. Remote deletions are ignored:
    what we hold is kept."""
    whole: list[str] = []
    tails: list[str] = []
    for rp, (size, mtime) in sorted(listing.items()):
        local = root.joinpath(*rp.split("/"))
        try:
            have = local.stat().st_size
        except OSError:
            have = None
        rec = held.get(rp)
        if have is not None and rec and rec[0] == size and rec[1] == mtime and have == size:
            continue
        if (have is not None and rec and have == rec[0] and rp.endswith(".jsonl")
                and rec[0] >= TAIL_MIN_SIZE and size > rec[0]):
            tails.append(rp)
        else:
            whole.append(rp)
    return whole, tails


def sync_one_dir(host: str, rel: str, root: pathlib.Path, listing: dict[str, tuple[int, int]], held: dict[str, list[int]],
                 windows: bool, warnings: list[str], vendor: str, stats: dict | None = None) -> bool:
    """Bring `root` (cache copy of <host>:~/<rel>) up to date. Updates `held` in place. Returns True if anything is held.

    `stats` (if given) accumulates what happened: files listed, unchanged, fetched whole, extended, bytes received."""
    whole, tails = plan_dir_sync(listing, held, root)
    st_ = stats if stats is not None else {}
    for k in ("listed", "unchanged", "new", "changed", "extended", "bytes"):
        st_.setdefault(k, 0)
    st_["listed"] += len(listing)
    st_["unchanged"] += len(listing) - len(whole) - len(tails)
    notes: dict = {"skipped_secret": 0, "skipped_links": 0}
    budget = PULL_MAX_BYTES
    problems: list[str] = []

    def record(written: dict[str, int]) -> None:
        for rp, size in written.items():
            lsz, lmt = listing.get(rp, (None, None))
            held[rp] = [size, lmt if lsz == size else -1]

    if whole:
        known_before = {rp for rp in whole if rp in held}
        written: dict[str, int] = {}
        # Names go to tar on stdin. GNU tar reads a leading "-" as an option and unquotes backslashes in such lists, and a
        # newline cannot be sent at all, so a directory holding such names is pulled whole instead.
        every_file = len(whole) > TREE_PULL_MIN_FILES or any(("\\" in n or "\n" in n or "\r" in n) for n in whole)
        ok, err, st = pull_tree(host, rel, root, windows, None if every_file else ["./" + n for n in whole], written, max_bytes=budget)
        record(written)
        got = sum(written.values())
        budget -= got
        st_["bytes"] += got
        st_["changed"] += len([rp for rp in written if rp in known_before])
        st_["new"] += len([rp for rp in written if rp not in known_before])
        for k in notes:
            notes[k] += st.get(k, 0) if st else 0
        if not ok:
            problems.append(err)
        elif not every_file:
            missed = [rp for rp in whole if rp not in written]
            if missed:
                problems.append(f"{len(missed)} file(s) the host listed did not arrive")
    for rp in tails:
        local = root.joinpath(*rp.split("/"))
        try:
            new_size = pull_tail(host, rel, rp, local, windows, max_bytes=max(budget, 1))
            gained = max(new_size - held[rp][0], 0)
            budget -= gained
            st_["bytes"] += gained
            st_["extended"] += 1
            held[rp] = [new_size, listing[rp][1] if new_size == listing[rp][0] else -1]
        except TailMismatch:
            written = {}
            ok, err, _ = pull_tree(host, rel, root, windows, ["./" + rp], written, max_bytes=max(budget, 1))
            record(written)
            got = sum(written.values())
            budget -= got
            st_["bytes"] += got
            st_["changed"] += len(written)
            if not ok:
                problems.append(err)
        except (PullError, OSError, subprocess.TimeoutExpired) as e:
            problems.append(f"{type(e).__name__}: {e}")
            break
    msgs = []
    if notes["skipped_secret"]:
        msgs.append(f"{notes['skipped_secret']} credential-like file(s) not copied")
    if notes["skipped_links"]:
        msgs.append(f"{notes['skipped_links']} symlink/special file(s) ignored")
    if msgs:
        warnings.append(f"{vendor}: {rel}: " + ", ".join(msgs))
    if problems:
        warnings.append(f"{vendor}: sync incomplete for {rel} ({problems[0]}); will resume next time")
    return bool(held)


def describe_sync(st: dict) -> str:
    """One line for the dashboard: what a sync of a host had to transfer."""
    moved = st["new"] + st["changed"] + st["extended"]
    if not moved:
        return f"Up to date ({plural(st['listed'], 'file')} checked, nothing new)"
    bits = []
    if st["new"]:
        bits.append(f"{st['new']:,} new")
    if st["changed"]:
        bits.append(f"{st['changed']:,} changed")
    if st["extended"]:
        bits.append(f"{st['extended']:,} extended")
    return ", ".join(bits) + f" · {human_bytes(st['bytes'])} · {st['unchanged']:,} unchanged"


def sync_remote_host(host: str) -> tuple[pathlib.Path | None, bool, str, list[str]]:
    """Bring cache/<host> up to date with the host's agent logs, transferring only what changed since last time.

    The cache is an archive, not a mirror: files the host has since deleted are kept."""
    warnings: list[str] = []
    if not valid_host(host):
        warnings.append(f"ignored invalid host name {host!r}; use an ssh_config alias such as 'my-laptop'")
        return None, False, "invalid host name", warnings
    dest = CACHE / host
    started = time.monotonic()
    # Migrate legacy cache/<host>/projects layout into cache/<host>/.claude/projects if needed
    legacy_projects = dest / "projects"
    new_claude_projects = dest / ".claude" / "projects"
    if legacy_projects.exists() and not new_claude_projects.exists():
        new_claude_projects.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(legacy_projects), str(new_claude_projects))

    PROGRESS.step(host, "list", "running", "Connecting and listing files")
    reachable, listing, windows = list_remote(host)
    if not reachable:
        if dest.exists() and any(dest.iterdir()):
            warnings.append("host unreachable; using cached copy")
            PROGRESS.step(host, "list", "warn", "Unreachable, using the cached copy")
            PROGRESS.step(host, "fetch", "skipped", "Nothing to fetch")
            return dest, False, "unreachable, using cached copy", warnings
        warnings.append("host unreachable; no cached copy available")
        PROGRESS.step(host, "list", "error", "Unreachable and nothing cached yet")
        return None, False, "unreachable, no cached copy", warnings
    n_listed = sum(len(v) for v in listing["dirs"].values()) + len(listing["files"])
    PROGRESS.step(host, "list", "done", f"{plural(n_listed, 'file')} on {'Windows' if windows else 'Unix'} host", files=n_listed)

    state = load_sync_state(dest)
    stats: dict = {}
    synced_any = False
    todo_dirs = [s for s in REMOTE_VENDOR_SPECS if s["is_dir"] and s["remote_rel"] in listing["dirs"]]
    PROGRESS.step(host, "fetch", "running", "Comparing with what is already cached", n=0, of=len(todo_dirs))
    done_dirs = 0
    for spec in REMOTE_VENDOR_SPECS:
        rel = spec["remote_rel"]
        target = dest / spec["local_rel"]
        if spec["is_dir"]:
            if rel not in listing["dirs"]:
                continue
            held = state["dirs"].setdefault(rel, {})
            try:
                if sync_one_dir(host, rel, target, listing["dirs"][rel], held, windows, warnings, spec["vendor"], stats):
                    synced_any = True
            finally:
                save_sync_state(dest, state)
            done_dirs += 1
            PROGRESS.step(host, "fetch", "running", f"{VENDOR_LABELS.get(spec['vendor'], spec['vendor'])}: {rel}",
                          n=done_dirs, of=len(todo_dirs), bytes=stats.get("bytes", 0))
            continue
        # single files (SQLite databases): copied whole, but only when size or mtime changed
        if rel not in listing["files"]:
            continue
        for suffix in ("",) + tuple(spec.get("sidecars", ())):
            r_rel = rel + suffix
            l_target = dest / (spec["local_rel"] + suffix)
            if r_rel not in listing["files"]:
                if suffix:  # a stale -wal/-shm next to a fresh database would corrupt reads
                    l_target.unlink(missing_ok=True)
                    state["files"].pop(r_rel, None)
                continue
            for k in ("listed", "unchanged", "new", "changed", "extended", "bytes"):
                stats.setdefault(k, 0)
            stats["listed"] += 1
            rec = state["files"].get(r_rel)
            if rec == list(listing["files"][r_rel]) and l_target.exists():
                synced_any = synced_any or not suffix
                stats["unchanged"] += 1
                continue
            tmp = l_target.with_name(l_target.name + ".new")
            tmp.parent.mkdir(parents=True, exist_ok=True)
            tmp.unlink(missing_ok=True)
            ok, err_msg = pull_file(host, r_rel, tmp, timeout_s=120 if suffix else PULL_TIMEOUT_S)
            if ok:
                stats["changed" if rec else "new"] += 1
                stats["bytes"] += tmp.stat().st_size
                os.replace(tmp, l_target)
                state["files"][r_rel] = list(listing["files"][r_rel])
                synced_any = synced_any or not suffix
            else:
                tmp.unlink(missing_ok=True)
                warnings.append(f"{spec['vendor']}: " + (f"sync failed for {r_rel} ({err_msg})" if not suffix else f"failed to copy {suffix} sidecar"))
        save_sync_state(dest, state)

    for k in ("listed", "unchanged", "new", "changed", "extended", "bytes"):
        stats.setdefault(k, 0)
    seconds = round(time.monotonic() - started, 2)
    LAST_SYNC[host] = {**stats, "seconds": seconds, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
    incomplete = any("sync incomplete" in w or "sync failed" in w for w in warnings)
    PROGRESS.step(host, "fetch", "warn" if incomplete else "done", describe_sync(stats), bytes=stats["bytes"])

    if synced_any or (dest.exists() and any(dest.iterdir())):
        return dest, True, "ok", warnings
    return None, False, "no agent data found", warnings


_USAGE_INDEXES: dict[str, UsageIndex] = {}


def usage_index_for(path: pathlib.Path) -> UsageIndex:
    key = str(path)
    if key not in _USAGE_INDEXES:
        _USAGE_INDEXES[key] = UsageIndex(path)
    return _USAGE_INDEXES[key]


def close_usage_indexes() -> None:
    for idx in _USAGE_INDEXES.values():
        idx.close()
    _USAGE_INDEXES.clear()


def parse_iso_local(ts: str | None) -> datetime.datetime | None:
    if not ts:
        return None
    try:
        s = ts.replace("Z", "+00:00")
        dt = datetime.datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(LOCAL_TZ)
    except Exception:
        return None


def collect_claude_for_machine(
    ccbin: list[str],
    machine: str,
    home_root: pathlib.Path,
    since: str | None,
    aliases: dict[str, str],
    pricing: dict,
    resolver: OriginResolver,
    host_online: bool,
    daily_rows: list[dict],
    session_rows: list[dict],
    hourly_agg: dict,
    unpriced: set[str],
    warnings: list[str] | None = None,
) -> bool:
    pdir = home_root / ".claude" / "projects"
    if not pdir.is_dir():
        return False
    args_since = ["--since", since] if since else []
    fake_home = None if home_root == pathlib.Path.home() else home_root

    # 1. Hourly buckets, unique cwds, per-(dir,date,model,cwd) / per-session token weights, titles, branches, effort.
    #    Read from the incremental index: each log is parsed once, then only the bytes appended since.
    since_iso = f"{since[:4]}-{since[4:6]}-{since[6:8]}" if since and len(since) == 8 else since
    PROGRESS.step(machine, "index", "running", "Reading new log data")
    idx = usage_index_for(CACHE / "usage-index.db")
    istats = idx.update(machine, pdir, parse_iso_local, lambda m: strip_model_prefix("claude", m))
    LAST_INDEX[machine] = dict(istats)
    PROGRESS.step(machine, "index", "done", describe_index(istats), **{k: istats[k] for k in ("files", "parsed", "appended", "bytes")})
    agg = idx.aggregates(machine, since_iso)
    all_cwds: set[str] = agg["all_cwds"]
    dir_cwds = agg["dir_cwds"]
    pdm_cwd_tokens = agg["pdm_cwd_tokens"]
    sess_cwd_tokens = agg["sess_cwd_tokens"]
    sess_titles = agg["sess_titles"]
    sess_branches = agg["sess_branches"]
    sess_efforts = agg["sess_efforts"]
    for (d, wd, hr, model), toks, n in agg["hourly"]:
        bucket = hourly_agg[(d, wd, hr, machine, "claude", model)]
        bucket["tokens"] += toks
        bucket["events"] += n
    unreadable_files = istats["unreadable"]

    if unreadable_files and warnings is not None:
        warnings.append(f"claude: skipped {unreadable_files} unreadable log file(s)")

    # Batch-resolve all unique cwds on this machine via git remote.origin.url
    PROGRESS.step(machine, "origins", "running", "Matching working directories to git repositories")
    asked, total = resolver.resolve_batch(machine, all_cwds, host_online=host_online)
    PROGRESS.step(machine, "origins", "done" if host_online or asked == 0 else "warn",
                  f"{plural(asked, 'new path')} checked, {total - asked:,} already known" if total else "No working directories",
                  asked=asked, total=total)
    PROGRESS.step(machine, "price", "running", "Pricing usage with ccusage")

    # Compute stable fallback name per Claude project dir (shortest/root cwd so subdirs don't become project names)
    dir_fallback: dict[str, str] = {}
    for raw_proj, counter in dir_cwds.items():
        if counter:
            # Prefer shortest path among cwds (typically the launch root directory)
            root_cwd = min(counter.keys(), key=lambda p: (len(p.replace("\\", "/").split("/")), -counter[p]))
            dir_fallback[raw_proj] = fallback_project_from_cwd(root_cwd, aliases)
        else:
            dir_fallback[raw_proj] = pretty_project(raw_proj, aliases)

    def resolve_claude_proj(raw_proj: str, cwd: str) -> str:
        fb = dir_fallback.get(raw_proj) or pretty_project(raw_proj, aliases)
        if not cwd:
            return fb
        return resolver.project_for_cwd(machine, cwd, fallback_name=fb)

    # 2. Per-project daily breakdowns from ccusage, accurately attributed by git origin URL
    res = run_ccusage(ccbin, ["claude", "daily", "--json", "--instances"] + args_since, fake_home=fake_home)
    projects = res.get("projects", {})
    agg_rows: dict[tuple[str, str, str], dict] = defaultdict(
        lambda: {"cost": 0.0, "inp": 0, "out": 0, "cr": 0, "cw": 0, "unpriced": False}
    )
    found = False
    for raw_proj, days in projects.items():
        default_fb = dir_fallback.get(raw_proj) or pretty_project(raw_proj, aliases)
        # Check if the directory's root cwd itself has an origin (fallback when a specific day/model has no cwd match)
        root_cwd = min(dir_cwds[raw_proj].keys(), key=lambda p: (len(p.replace("\\", "/").split("/")), -dir_cwds[raw_proj][p])) if dir_cwds.get(raw_proj) else ""
        default_proj = resolve_claude_proj(raw_proj, root_cwd) if root_cwd else default_fb

        for day in days:
            date = day.get("date") or day.get("period")
            if not date:
                continue
            for mb in day.get("modelBreakdowns", []):
                raw_model = mb.get("modelName", "unknown")
                model = strip_model_prefix("claude", raw_model)
                inp = int(mb.get("inputTokens", 0) or 0)
                out = int(mb.get("outputTokens", 0) or 0)
                cr = int(mb.get("cacheReadTokens", 0) or 0)
                cw = int(mb.get("cacheCreationTokens", 0) or 0)
                cost = float(mb.get("cost", 0) or 0)
                missing = bool(mb.get("missingPricing", False))
                if missing and cost == 0:
                    override = custom_cost(raw_model, inp, out, cr, cw, pricing) or custom_cost(model, inp, out, cr, cw, pricing)
                    if override is not None:
                        cost = override
                        missing = False
                    else:
                        unpriced.add(model)

                cwd_weights = pdm_cwd_tokens.get((raw_proj, date, model))
                if cwd_weights:
                    proj_weights: dict[str, int] = defaultdict(int)
                    for c, w in cwd_weights.items():
                        proj_weights[resolve_claude_proj(raw_proj, c)] += w
                else:
                    proj_weights = {default_proj: 1}

                total_w = sum(proj_weights.values()) or 1
                for proj_name, w in proj_weights.items():
                    frac = w / total_w
                    b = agg_rows[(date, proj_name, model)]
                    b["cost"] += cost * frac
                    b["inp"] += round(inp * frac)
                    b["out"] += round(out * frac)
                    b["cr"] += round(cr * frac)
                    b["cw"] += round(cw * frac)
                    b["unpriced"] = b["unpriced"] or missing
                found = True

    for (date, proj_name, model), b in sorted(agg_rows.items()):
        daily_rows.append({
            "date": date,
            "machine": machine,
            "vendor": "claude",
            "project": proj_name,
            "model": model,
            "cost": round(b["cost"], 6),
            "inputTokens": b["inp"],
            "outputTokens": b["out"],
            "cacheReadTokens": b["cr"],
            "cacheWriteTokens": b["cw"],
            "totalTokens": b["inp"] + b["out"] + b["cr"] + b["cw"],
            "unpriced": b["unpriced"],
        })

    # 3. Sessions (attributed to each session's dominant git origin repo by token weight)
    sres = run_ccusage(ccbin, ["claude", "session", "--json"] + args_since, fake_home=fake_home)
    for s in sres.get("sessions", []):
        sid = s.get("sessionId") or s.get("id") or ""
        if not sid:
            continue
        raw_proj = s.get("projectPath", "")
        scwds = sess_cwd_tokens.get(sid)
        worktree = None
        if scwds:
            proj_w: dict[str, int] = defaultdict(int)
            wt_w: dict[str, int] = defaultdict(int)
            for c, w in scwds.items():
                proj_w[resolve_claude_proj(raw_proj, c)] += w
                wt_name = resolver.worktree_for_cwd(machine, c)
                if wt_name:
                    wt_w[wt_name] += w
            proj = max(proj_w.items(), key=lambda kv: kv[1])[0]
            if wt_w:
                worktree = max(wt_w.items(), key=lambda kv: kv[1])[0]
        else:
            root_cwd = min(dir_cwds[raw_proj].keys(), key=lambda p: (len(p.replace("\\", "/").split("/")), -dir_cwds[raw_proj][p])) if dir_cwds.get(raw_proj) else ""
            proj = resolve_claude_proj(raw_proj, root_cwd) if root_cwd else pretty_project(raw_proj, aliases)
        models = [strip_model_prefix("claude", m) for m in s.get("modelsUsed", [])]
        inp = int(s.get("inputTokens", 0) or 0)
        out = int(s.get("outputTokens", 0) or 0)
        cr = int(s.get("cacheReadTokens", 0) or 0)
        cw = int(s.get("cacheCreationTokens", 0) or 0)
        cost = float(s.get("totalCost", 0) or 0)
        branch = sess_branches[sid].most_common(1)[0][0] if sess_branches.get(sid) else None
        effort = sess_efforts[sid].most_common(1)[0][0] if sess_efforts.get(sid) else None
        session_rows.append({
            "id": sid,
            "title": sess_titles.get(sid) or sid[:8],
            "machine": machine,
            "vendor": "claude",
            "project": proj,
            "worktree": worktree,
            "branch": branch,
            "effort": effort,
            "firstActivity": s.get("firstActivity") or "",
            "lastActivity": s.get("lastActivity") or "",
            "cost": round(cost, 6),
            "inputTokens": inp,
            "outputTokens": out,
            "cacheReadTokens": cr,
            "cacheWriteTokens": cw,
            "totalTokens": inp + out + cr + cw,
            "models": models,
            "unpriced": False,
        })
    return found


def load_antigravity_summaries(ag_dir: pathlib.Path, warnings: list[str] | None = None) -> dict[str, dict]:
    db = ag_dir / "conversation_summaries.db"
    if not db.exists():
        return {}
    out: dict[str, dict] = {}
    con = None
    try:
        # Copy DB (+ optional WAL/SHM sidecars) to a temp dir so WAL-mode SQLite
        # works reliably even when ag_dir is a read-only bind mount (e.g. Docker :ro)
        # and avoids holding locks on the live database.
        with tempfile.TemporaryDirectory() as td:
            dst = pathlib.Path(td) / db.name
            shutil.copy2(db, dst)
            for suffix in ("-wal", "-shm"):
                src = ag_dir / (db.name + suffix)
                if src.exists():
                    try:
                        shutil.copy2(src, pathlib.Path(td) / (db.name + suffix))
                    except FileNotFoundError:
                        pass
            con = sqlite3.connect(str(dst))
            try:  # close before the temp dir goes: Windows cannot delete a database that is still open
                tables = {
                    r[0]
                    for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                if "conversation_summaries" not in tables:
                    if tables:
                        msg = f"antigravity: {db.name} missing conversation_summaries table"
                        print(f"  [warn] {msg}", file=sys.stderr)
                        if warnings is not None:
                            warnings.append(msg)
                    return {}
                rows = con.execute(
                    "SELECT conversation_id, title, workspace_uris FROM conversation_summaries"
                ).fetchall()
            finally:
                con.close()
                con = None
        for cid, title, w_uris in rows:
            proj = ""
            if w_uris:
                try:
                    uris = json.loads(w_uris)
                    if isinstance(uris, list) and uris:
                        proj = uris[0]
                except Exception:
                    proj = str(w_uris)
            out[cid] = {"title": title or cid[:8], "workspace": proj}
    except Exception as e:
        msg = f"antigravity: failed to read {db.name} ({e})"
        print(f"  [warn] {msg}", file=sys.stderr)
        if warnings is not None:
            warnings.append(msg)
    finally:
        if con is not None:
            con.close()
    return out


def collect_antigravity_for_machine(
    ccbin: list[str],
    machine: str,
    home_root: pathlib.Path,
    since: str | None,
    aliases: dict[str, str],
    pricing: dict,
    resolver: OriginResolver,
    host_online: bool,
    daily_rows: list[dict],
    session_rows: list[dict],
    hourly_agg: dict,
    unpriced: set[str],
    warnings: list[str] | None = None,
) -> bool:
    ag_dir = home_root / ".gemini" / "antigravity-cli"
    brain_dir = ag_dir / "brain"
    if not brain_dir.is_dir():
        return False

    summaries = load_antigravity_summaries(ag_dir, warnings=warnings)
    ag_workspaces = {m.get("workspace", "") for m in summaries.values() if m.get("workspace")}
    resolver.resolve_batch(machine, ag_workspaces, host_online=host_online)
    since_iso = f"{since[:4]}-{since[4:6]}-{since[6:8]}" if since and len(since) == 8 else since

    # Optional: ask ccusage antigravity for any LiteLLM pricing it might know
    ccusage_rates: dict[str, dict] = {}
    if home_root == pathlib.Path.home():
        args_since = ["--since", since] if since else []
        cc_ag = run_ccusage(ccbin, ["antigravity", "daily", "--json"] + args_since)
        for d in cc_ag.get("daily", []):
            for mb in d.get("modelBreakdowns", []):
                if not mb.get("missingPricing") and float(mb.get("cost", 0) or 0) > 0:
                    ccusage_rates[mb["modelName"]] = mb

    agg_daily: dict[tuple[str, str, str], dict] = defaultdict(
        lambda: {"inp": 0, "out": 0, "cr": 0, "cw": 0, "cost": 0.0, "unpriced": False}
    )
    found = False
    unattributed_convs = 0
    unreadable_transcripts = 0

    for conv_dir in sorted(brain_dir.iterdir()):
        if not conv_dir.is_dir():
            continue
        tfile = conv_dir / ".system_generated" / "logs" / "transcript.jsonl"
        if not tfile.exists():
            continue
        cid = conv_dir.name
        meta = summaries.get(cid, {})
        ws = meta.get("workspace", "")
        proj = resolver.project_for_cwd(machine, ws) if ws else pretty_project("", aliases)
        title = meta.get("title") or cid[:8]

        s_inp = s_out = s_cr = s_cw = 0
        s_cost = 0.0
        s_unpriced = False
        s_models: set[str] = set()
        first_ts: datetime.datetime | None = None
        last_ts: datetime.datetime | None = None

        try:
            with tfile.open("r", errors="ignore") as fh:
                for line in fh:
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if obj.get("type") != "PLANNER_RESPONSE":
                        continue
                    inp = int(obj.get("input_tokens") or 0)
                    out = int(obj.get("output_tokens") or 0)
                    cr = int(obj.get("cache_read_tokens") or 0)
                    cw = int(obj.get("cache_creation_tokens") or 0)
                    if inp + out + cr + cw == 0:
                        continue
                    dt = parse_iso_local(obj.get("created_at"))
                    if dt is None:
                        continue
                    date_str = dt.strftime("%Y-%m-%d")
                    if since_iso and date_str < since_iso:
                        continue
                    model = str(obj.get("model") or "gemini-unknown")
                    c_override = custom_cost(model, inp, out, cr, cw, pricing)
                    if c_override is not None:
                        step_cost = c_override
                        step_unpriced = False
                    else:
                        step_cost = 0.0
                        step_unpriced = True
                        unpriced.add(model)

                    key = (date_str, proj, model)
                    b = agg_daily[key]
                    b["inp"] += inp
                    b["out"] += out
                    b["cr"] += cr
                    b["cw"] += cw
                    b["cost"] += step_cost
                    b["unpriced"] = b["unpriced"] or step_unpriced

                    hkey = (date_str, dt.weekday(), dt.hour, machine, "antigravity", model)
                    hourly_agg[hkey]["tokens"] += inp + out + cr + cw
                    hourly_agg[hkey]["events"] += 1
                    hourly_agg[hkey]["cost"] += step_cost

                    s_inp += inp
                    s_out += out
                    s_cr += cr
                    s_cw += cw
                    s_cost += step_cost
                    s_unpriced = s_unpriced or step_unpriced
                    s_models.add(model)
                    if first_ts is None or dt < first_ts:
                        first_ts = dt
                    if last_ts is None or dt > last_ts:
                        last_ts = dt
                    found = True
        except Exception:
            unreadable_transcripts += 1
            continue

        if s_inp + s_out + s_cr + s_cw > 0:
            if not ws:
                unattributed_convs += 1
            session_rows.append({
                "id": cid,
                "title": title,
                "machine": machine,
                "vendor": "antigravity",
                "project": proj,
                "firstActivity": first_ts.isoformat() if first_ts else "",
                "lastActivity": last_ts.isoformat() if last_ts else "",
                "cost": round(s_cost, 6),
                "inputTokens": s_inp,
                "outputTokens": s_out,
                "cacheReadTokens": s_cr,
                "cacheWriteTokens": s_cw,
                "totalTokens": s_inp + s_out + s_cr + s_cw,
                "models": sorted(s_models),
                "unpriced": s_unpriced,
            })

    for (date_str, proj, model), b in sorted(agg_daily.items()):
        daily_rows.append({
            "date": date_str,
            "machine": machine,
            "vendor": "antigravity",
            "project": proj,
            "model": model,
            "cost": round(b["cost"], 6),
            "inputTokens": b["inp"],
            "outputTokens": b["out"],
            "cacheReadTokens": b["cr"],
            "cacheWriteTokens": b["cw"],
            "totalTokens": b["inp"] + b["out"] + b["cr"] + b["cw"],
            "unpriced": b["unpriced"],
        })
    if unreadable_transcripts and warnings is not None:
        warnings.append(f"antigravity: skipped {unreadable_transcripts} unreadable transcript(s)")
    if unattributed_convs and warnings is not None:
        warnings.append(
            f"antigravity: {unattributed_convs} conversation(s) missing summary metadata (grouped under (no project))"
        )
    return found


def _pi_first_text(content) -> str:
    """First line of text in a pi message's content (a string or a list of content blocks)."""
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        text = next((b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"), "")
    else:
        text = ""
    line = next((ln.strip() for ln in str(text).splitlines() if ln.strip()), "")
    return line[:80]


def collect_pi_for_machine(
    machine: str,
    home_root: pathlib.Path,
    since: str | None,
    aliases: dict[str, str],
    pricing: dict,
    resolver: OriginResolver,
    host_online: bool,
    daily_rows: list[dict],
    session_rows: list[dict],
    hourly_agg: dict,
    unpriced: set[str],
    warnings: list[str] | None = None,
) -> bool:
    """pi-agent sessions, read directly so each session gets its project (from its cwd) like Claude Code's do.

    A session file (~/.pi/agent/sessions/<dir>/<time>_<id>.jsonl) starts with {"type": "session", "id", "cwd"};
    assistant messages carry usage {input, output, cacheRead, cacheWrite, cost: {total}} and the model. pi prices
    the call itself (local models cost 0); customPricing overrides a zero cost. Model names keep ccusage's "[pi] "
    prefix so older rows and these line up.
    """
    sdir = home_root / ".pi" / "agent" / "sessions"
    if not sdir.is_dir():
        return False
    since_iso = f"{since[:4]}-{since[4:6]}-{since[6:8]}" if since and len(since) == 8 else since
    parsed: list[dict] = []
    unreadable = 0
    for f in sorted(sdir.rglob("*.jsonl")):
        sess = {"id": "", "cwd": "", "title": "", "events": []}
        try:
            with f.open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    if obj.get("type") == "session":
                        sess["id"] = str(obj.get("id") or sess["id"])
                        sess["cwd"] = str(obj.get("cwd") or sess["cwd"])
                        continue
                    msg = obj.get("message")
                    if obj.get("type") != "message" or not isinstance(msg, dict):
                        continue
                    if msg.get("role") == "user" and not sess["title"]:
                        sess["title"] = _pi_first_text(msg.get("content"))
                    usage = msg.get("usage")
                    if msg.get("role") != "assistant" or not isinstance(usage, dict):
                        continue
                    dt = parse_iso_local(obj.get("timestamp"))
                    if dt is None:
                        continue
                    toks = [int(usage.get(k, 0) or 0) for k in ("input", "output", "cacheRead", "cacheWrite")]
                    if not sum(toks):
                        continue
                    cost_obj = usage.get("cost")
                    sess["events"].append((dt, f"[pi] {msg.get('model') or 'unknown'}", *toks,
                                           float(cost_obj.get("total", 0) or 0) if isinstance(cost_obj, dict) else None))
        except OSError:
            unreadable += 1
            continue
        if not sess["id"]:
            sess["id"] = f.stem.rsplit("_", 1)[-1]
        if sess["events"]:
            parsed.append(sess)
    if unreadable and warnings is not None:
        warnings.append(f"pi: skipped {unreadable} unreadable session file(s)")
    if not parsed:
        return False

    resolver.resolve_batch(machine, {s["cwd"] for s in parsed if s["cwd"]}, host_online=host_online)
    agg: dict[tuple[str, str, str], dict] = defaultdict(lambda: {"inp": 0, "out": 0, "cr": 0, "cw": 0, "cost": 0.0, "unpriced": False})
    for s in parsed:
        proj = resolver.project_for_cwd(machine, s["cwd"]) if s["cwd"] else f"({VENDOR_LABELS['pi']})"
        tot = {"inp": 0, "out": 0, "cr": 0, "cw": 0, "cost": 0.0}
        models: set[str] = set()
        first = last = None
        any_unpriced = False
        for dt, model, inp, out, cr, cw, cost in s["events"]:
            date_str = dt.strftime("%Y-%m-%d")
            if since_iso and date_str < since_iso:
                continue
            missing = cost is None
            if not cost:
                override = custom_cost(model, inp, out, cr, cw, pricing)
                if override is not None:
                    cost, missing = override, False
            cost = cost or 0.0
            if missing:
                unpriced.add(model)
            b = agg[(date_str, proj, model)]
            b["inp"] += inp; b["out"] += out; b["cr"] += cr; b["cw"] += cw; b["cost"] += cost
            b["unpriced"] = b["unpriced"] or missing
            h = hourly_agg[(date_str, dt.weekday(), dt.hour, machine, "pi", model)]
            h["tokens"] += inp + out + cr + cw
            h["events"] += 1
            h["cost"] += cost
            for k, v in (("inp", inp), ("out", out), ("cr", cr), ("cw", cw), ("cost", cost)):
                tot[k] += v
            models.add(model)
            any_unpriced = any_unpriced or missing
            first = dt if first is None or dt < first else first
            last = dt if last is None or dt > last else last
        if first is None:
            continue
        session_rows.append({
            "id": s["id"],
            "title": s["title"] or s["id"][:8],
            "machine": machine,
            "vendor": "pi",
            "project": proj,
            "worktree": resolver.worktree_for_cwd(machine, s["cwd"]) if s["cwd"] else None,
            "branch": None,
            "effort": None,
            "firstActivity": first.isoformat(),
            "lastActivity": last.isoformat(),
            "cost": round(tot["cost"], 6),
            "inputTokens": tot["inp"],
            "outputTokens": tot["out"],
            "cacheReadTokens": tot["cr"],
            "cacheWriteTokens": tot["cw"],
            "totalTokens": tot["inp"] + tot["out"] + tot["cr"] + tot["cw"],
            "models": sorted(models),
            "unpriced": any_unpriced,
        })
    for (date_str, proj, model), b in sorted(agg.items()):
        daily_rows.append({
            "date": date_str,
            "machine": machine,
            "vendor": "pi",
            "project": proj,
            "model": model,
            "cost": round(b["cost"], 6),
            "inputTokens": b["inp"],
            "outputTokens": b["out"],
            "cacheReadTokens": b["cr"],
            "cacheWriteTokens": b["cw"],
            "totalTokens": b["inp"] + b["out"] + b["cr"] + b["cw"],
            "unpriced": b["unpriced"],
        })
    return bool(agg)


def collect_other_ccusage_vendors(
    ccbin: list[str],
    machine: str,
    home_root: pathlib.Path,
    since: str | None,
    pricing: dict,
    daily_rows: list[dict],
    unpriced: set[str],
    handled_vendors: set[str],
) -> set[str]:
    """Auto-discover ANY other coding agent CLI supported by ccusage (codex, gemini, opencode, copilot, cline, etc.)."""
    args = ["daily", "--json", "--by-agent"]
    if since:
        args += ["--since", since]
    fake_home = None if home_root == pathlib.Path.home() else home_root
    res = run_ccusage(ccbin, args, fake_home=fake_home)
    discovered: set[str] = set()
    for day in res.get("daily", []):
        date = day.get("period") or day.get("date")
        if not date:
            continue
        for agent_block in day.get("agents", []):
            vid = agent_block.get("agent")
            if not vid or vid in handled_vendors or vid == "all":
                continue
            discovered.add(vid)
            for mb in agent_block.get("modelBreakdowns", []):
                model = mb.get("modelName", "unknown")
                inp = int(mb.get("inputTokens", 0) or 0)
                out = int(mb.get("outputTokens", 0) or 0)
                cr = int(mb.get("cacheReadTokens", 0) or 0)
                cw = int(mb.get("cacheCreationTokens", 0) or 0)
                cost = float(mb.get("cost", 0) or 0)
                missing = bool(mb.get("missingPricing", False))
                if missing and cost == 0:
                    override = custom_cost(model, inp, out, cr, cw, pricing)
                    if override is not None:
                        cost = override
                        missing = False
                    else:
                        unpriced.add(model)
                daily_rows.append({
                    "date": date,
                    "machine": machine,
                    "vendor": vid,
                    "project": f"({VENDOR_LABELS.get(vid, vid)})",
                    "model": model,
                    "cost": round(cost, 6),
                    "inputTokens": inp,
                    "outputTokens": out,
                    "cacheReadTokens": cr,
                    "cacheWriteTokens": cw,
                    "totalTokens": inp + out + cr + cw,
                    "unpriced": missing,
                })
    return discovered


def main() -> None:
    cfg = load_config()
    aliases = cfg.get("projectAliases", {})
    pricing = cfg.get("customPricing", {})
    since = cfg.get("since")
    if since:
        since = str(since).replace("-", "")
    local_name = socket.gethostname() if cfg.get("machines", {}).get("local", "auto") == "auto" else cfg["machines"]["local"]
    remotes = list(dict.fromkeys(cfg.get("machines", {}).get("remotes", [])))

    ccbin = resolve_ccusage_bin()
    print(f"Using ccusage: {' '.join(ccbin)}")

    sources: list[tuple[str, pathlib.Path]] = [(local_name, pathlib.Path.home())]
    status: dict[str, dict] = {}
    PROGRESS.plan([local_name] + remotes)

    if remotes:
        print(f"Syncing {len(remotes)} remote host(s) in parallel...")
        with ThreadPoolExecutor(max_workers=min(6, len(remotes))) as ex:
            results = list(ex.map(lambda h: (h, *sync_remote_host(h)), remotes))
        for host, root, fresh, note, host_warnings in results:
            if root is None:
                status[host] = {"state": note, "fresh": False, "vendors": [], "warnings": host_warnings}
            else:
                sources.append((host, root))
                status[host] = {"state": note, "fresh": fresh, "vendors": [], "warnings": host_warnings}

    resolver = OriginResolver(local_name, aliases)
    daily_rows: list[dict] = []
    session_rows: list[dict] = []
    hourly_agg: dict[tuple[str, int, int, str, str, str], dict] = defaultdict(
        lambda: {"tokens": 0, "events": 0, "cost": 0.0}
    )
    unpriced: set[str] = set()
    detected_vendors: set[str] = set()

    for machine, home_root in sources:
        print(f"Collecting {machine} from {home_root}...")
        status.setdefault(machine, {"state": "ok", "fresh": True, "vendors": [], "warnings": []})
        machine_warnings: list[str] = status[machine].setdefault("warnings", [])
        host_online = bool(status[machine].get("fresh", True))
        machine_vendors: list[str] = []
        handled: set[str] = set()
        PROGRESS.step(machine, "price", "running", "Pricing usage with ccusage")

        if collect_claude_for_machine(
            ccbin, machine, home_root, since, aliases, pricing,
            resolver, host_online, daily_rows, session_rows, hourly_agg, unpriced,
            warnings=machine_warnings,
        ):
            machine_vendors.append("claude")
            handled.add("claude")
            detected_vendors.add("claude")
        if collect_antigravity_for_machine(
            ccbin, machine, home_root, since, aliases, pricing,
            resolver, host_online, daily_rows, session_rows, hourly_agg, unpriced,
            warnings=machine_warnings,
        ):
            machine_vendors.append("antigravity")
            handled.add("antigravity")
            detected_vendors.add("antigravity")
        if collect_pi_for_machine(
            machine, home_root, since, aliases, pricing,
            resolver, host_online, daily_rows, session_rows, hourly_agg, unpriced,
            warnings=machine_warnings,
        ):
            machine_vendors.append("pi")
            handled.add("pi")
            detected_vendors.add("pi")

        other = collect_other_ccusage_vendors(ccbin, machine, home_root, since, pricing, daily_rows, unpriced, handled)
        for v in sorted(other):
            machine_vendors.append(v)
            detected_vendors.add(v)

        status[machine]["vendors"] = machine_vendors
        PROGRESS.step(machine, "price", "done", (f"Priced {plural(len(machine_vendors), 'agent')}: " + ", ".join(machine_vendors)) if machine_vendors else "No agent data found")
        if machine in LAST_SYNC:
            status[machine]["sync"] = LAST_SYNC[machine]
        if machine in LAST_INDEX:
            status[machine]["index"] = LAST_INDEX[machine]

    resolver.save()
    close_usage_indexes()
    PROGRESS.step("*", "write", "running", "Writing the report")

    # Allocate daily cost proportionally into hourly buckets (per model when available) for richer hourly cost charts
    cost_by_day_mvm: dict[tuple[str, str, str, str], float] = defaultdict(float)
    cost_by_day_mv: dict[tuple[str, str, str], float] = defaultdict(float)
    for r in daily_rows:
        cost_by_day_mvm[(r["date"], r["machine"], r["vendor"], r["model"])] += r["cost"]
        cost_by_day_mv[(r["date"], r["machine"], r["vendor"])] += r["cost"]
    tok_by_day_mvm: dict[tuple[str, str, str, str], int] = defaultdict(int)
    tok_by_day_mv: dict[tuple[str, str, str], int] = defaultdict(int)
    for (d, _dow, _h, m, v, model), b in hourly_agg.items():
        tok_by_day_mvm[(d, m, v, model)] += b["tokens"]
        tok_by_day_mv[(d, m, v)] += b["tokens"]

    hourly_rows = []
    for (d, dow, h, m, v, model), b in sorted(hourly_agg.items()):
        est_cost = b["cost"]
        if est_cost == 0:
            m_tok = tok_by_day_mvm[(d, m, v, model)]
            m_cost = cost_by_day_mvm[(d, m, v, model)]
            if model and m_tok > 0 and m_cost > 0:
                est_cost = m_cost * (b["tokens"] / m_tok)
            elif not model and tok_by_day_mv[(d, m, v)] > 0 and cost_by_day_mv[(d, m, v)] > 0:
                est_cost = cost_by_day_mv[(d, m, v)] * (b["tokens"] / tok_by_day_mv[(d, m, v)])
        hourly_rows.append({
            "date": d,
            "dow": dow,
            "hour": h,
            "machine": m,
            "vendor": v,
            "model": model,
            "cost": round(est_cost, 6),
            "tokens": b["tokens"],
            "events": b["events"],
        })

    all_vendor_ids = sorted(detected_vendors | set(cfg.get("vendors", {}).keys()))
    vendors_list = []
    for vid in all_vendor_ids:
        vm = vendor_meta(vid, cfg)
        vm["detected"] = vid in detected_vendors
        if vm["detected"] or vm["enabled"]:
            vendors_list.append(vm)

    # Sort daily rows & sessions
    daily_rows.sort(key=lambda r: (r["date"], r["vendor"], r["machine"], r["project"], r["model"]))
    session_rows.sort(key=lambda s: (s["cost"], s["totalTokens"]), reverse=True)

    all_warnings = [
        f"[{m}] {w}"
        for m, info in sorted(status.items())
        for w in info.get("warnings", [])
    ]

    payload = {
        "generated": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "timezone": str(LOCAL_TZ),
        "status": status,
        "warnings": all_warnings,
        "machines": sorted({m for m, _ in sources} | set(status.keys())),
        "vendors": vendors_list,
        "projectOrigins": resolver.origins_by_project,
        "projectWorktrees": {k: sorted(v) for k, v in sorted(resolver.worktrees_by_project.items())},
        "daily": daily_rows,
        "sessions": session_rows[:500],
        "hourly": hourly_rows,
        "unpricedModels": sorted(unpriced),
        "customPricing": pricing,
    }

    encoded = json.dumps(payload, separators=(",", ":"))
    PUBLIC_DATA.parent.mkdir(parents=True, exist_ok=True)
    PUBLIC_DATA.write_text(encoded)
    if DIST_DATA.parent.is_dir():
        DIST_DATA.write_text(encoded)

    PROGRESS.step("*", "write", "done", f"{len(daily_rows):,} daily rows, {len(session_rows):,} sessions")

    # Keep lightweight legacy summary comment optional
    total_cost = sum(r["cost"] for r in daily_rows)
    total_tokens = sum(r["totalTokens"] for r in daily_rows)
    print(
        f"Done: {len(daily_rows)} daily rows, {len(session_rows)} sessions, "
        f"{len(hourly_rows)} hourly buckets, vendors={sorted(detected_vendors)}, "
        f"total=${total_cost:.2f}, tokens={total_tokens:,}, unpriced={sorted(unpriced)}, "
        f"warnings={len(all_warnings)}"
    )
    print(f"Status: {status}")


if __name__ == "__main__":
    main()
