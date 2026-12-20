#!/usr/bin/env bash
# Idempotent setup script for Agent Spending on Linux (systemd) or macOS (launchd).
# Remote hosts do NOT need this script — only SSH access is required.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="${1:-}"
PORT="${PORT:-8791}"
BIND_HOST="${BIND_HOST:-127.0.0.1}"

echo "==> Checking prerequisites in $ROOT"
for cmd in python3 git ssh; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Missing required tool: $cmd" >&2
    exit 1
  fi
done

if command -v npm >/dev/null 2>&1; then
  echo "==> Building frontend (dist/)"
  (cd "$ROOT" && npm ci && npm run build)
else
  echo "Warning: npm not found; skipping frontend build (install Node.js or use Docker Compose)."
fi

[ -f "$ROOT/config.json" ] || { cp "$ROOT/config.example.json" "$ROOT/config.json"; echo "==> Created config.json (add your SSH host aliases under machines.remotes)"; }

echo "==> Running initial collection"
python3 "$ROOT/collect.py"

install_systemd() {
  local unit_dir="$HOME/.config/systemd/user"
  mkdir -p "$unit_dir"
  local node_bin
  node_bin="$(dirname "$(command -v node 2>/dev/null || echo /usr/bin/node)")"
  cat >"$unit_dir/agent-spending.service" <<EOF
[Unit]
Description=Agent spending dashboard (server.py)
After=network.target

[Service]
Environment=PATH=$node_bin:/usr/local/bin:/usr/bin:/bin
Environment=BIND_HOST=$BIND_HOST
Environment=PORT=$PORT
Environment=REFRESH_HOUR=6
ExecStart=$(command -v python3) $ROOT/server.py
Restart=on-failure

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now agent-spending.service
  echo "==> Enabled agent-spending.service on http://$BIND_HOST:$PORT (auto-sync daily at 06:00)"
}

install_launchd() {
  local agents_dir="$HOME/Library/LaunchAgents"
  local plist="$agents_dir/com.agentspending.dashboard.plist"
  mkdir -p "$agents_dir"
  cat >"$plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.agentspending.dashboard</string>
  <key>ProgramArguments</key>
  <array>
    <string>$(command -v python3)</string>
    <string>$ROOT/server.py</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>BIND_HOST</key><string>$BIND_HOST</string>
    <key>PORT</key><string>$PORT</string>
    <key>REFRESH_HOUR</key><string>6</string>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
</dict>
</plist>
EOF
  launchctl unload "$plist" 2>/dev/null || true
  launchctl load "$plist"
  echo "==> Loaded $plist on http://$BIND_HOST:$PORT (auto-sync daily at 06:00)"
}

case "$MODE" in
  --systemd) install_systemd ;;
  --launchd) install_launchd ;;
  "")
    echo ""
    echo "Build & initial sync complete. Start manually with:"
    echo "  REFRESH_HOUR=6 python3 $ROOT/server.py"
    echo "Or install as a service:"
    echo "  bash scripts/setup.sh --systemd   # Linux"
    echo "  bash scripts/setup.sh --launchd   # macOS"
    ;;
  *)
    echo "Usage: bash scripts/setup.sh [--systemd | --launchd]" >&2
    exit 1
    ;;
esac
