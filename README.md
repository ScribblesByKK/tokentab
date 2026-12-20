# Agent Spending

Multi-vendor AI coding agent spending & usage dashboard across Linux, macOS, and Windows hosts over SSH/Tailscale.

## Minimal Stack

Every dependency earns its place:
- **Build-time only:** Vite + React + TypeScript + Tailwind + Recharts + Lucide (compiled to static `dist/`)
- **Runtime (zero Node.js, zero pip deps, zero DB, zero Nginx):**
  - `python3` stdlib (`server.py` serves `dist/`, `POST /api/refresh`, `GET /api/status`, optional daily scheduler via `REFRESH_HOUR`)
  - `collect.py` (incremental SSH pull sync, git `origin` & worktree grouping, Antigravity transcript parser, Claude session titles/branches/hourly activity)
  - Standalone statically linked `ccusage` binary (6.9 MB ELF, parses Claude + 20+ agent CLIs with LiteLLM pricing)
  - `openssh-client` + `git`

## Features

- Auto-detects any coding agent CLI supported by `ccusage` plus rich collectors for **Claude Code** and **Antigravity**.
- Resolves projects by **git `origin` repo name** (with parent repo / worktree grouping for local repos & deleted `.claude/worktrees/*`).
- Compact date bar with quick presets (`Today`, `7d`, `30d`, `MTD`, `All`), unified Date/Month/Custom popover, vendor dot pills, `Filters` popover, URL query sync, `[` / `]` keyboard stepping, and `localStorage`-persisted segment selections.
- Stacked time-series (auto-hourly for short ranges, `vs prev`, cumulative), P25/P50/P75 vs linear month-end scenario cone, plan economics / ROI table, 26-week activity heatmap, 7×24 busiest hours, token & cache efficiency, Pareto curve, searchable top sessions (`aiTitle`, `branch`, `effort`, `worktree`), live **Plans & Pricing** drawer for unpriced models, and CSV export.
- On-demand **Sync** button in header (`POST /api/refresh`) to pull machines that weren't awake at 06:00.

## Configuration

Edit `config.json`:
- `machines.remotes`: SSH host aliases (e.g., `["work-laptop", "mac-mini", "gaming-pc"]`). Names must be plain aliases or DNS names (letters, digits, `.`, `_`, `-`); copy `config.example.json` to `config.json` first
- `vendors`: display label, color, plan name, `monthlyFee`, `billing` (`subscription` | `payg`)
- `customPricing.models`: optional USD per 1M token overrides for unpriced models (e.g., `gemini-helium-high`)
- `since`: `null` for all history or `"YYYYMMDD"`
- `projectAliases`: optional rename map

## Requirements and platforms

Python 3.10+, `git` and an OpenSSH client on the machine that hosts the dashboard (Linux, macOS or Windows, all covered by CI). Machines you pull from only need an SSH server and `tar` (built in on Linux, macOS and Windows 10+).

## How syncing scales

Each run lists the agent files on every remote (size and mtime, one SSH call per host), fetches only what is new or
changed, extends large session logs from the last byte it already has, and parses only the bytes added since the last run
(a small SQLite index in `cache/usage-index.db`). With nothing new, a four-machine sync takes a few seconds regardless of
how much history you have. `cache/` is an archive: logs a host later deletes are kept. Delete `cache/` to rebuild from scratch.

Local logs are read in place, so on the machine running Tokentab the history is whatever the agent keeps (Claude Code
removes transcripts after 30 days unless `cleanupPeriodDays` is raised in `~/.claude/settings.json`).

## Run on host (systemd)

```bash
npm ci && npm run build
python3 collect.py
python3 server.py   # http://127.0.0.1:8791
```

## Run in Docker

```bash
docker compose pull
docker compose up -d
```

`docker-compose.yml` uses `network_mode: host` so SSH resolves names (Tailscale MagicDNS, mDNS) exactly like your shell, and mounts `~/.ssh` and your local agent logs read-only. The container runs unprivileged with a read-only root filesystem. Add extra workspaces (for git `origin` lookup) or a timezone in a git-ignored `docker-compose.override.yml`.

The dashboard listens on `127.0.0.1` only. To reach it from other devices set `BIND_HOST=0.0.0.0` **and** `DASHBOARD_PASSWORD`; the server refuses to start publicly without a password. See [SECURITY.md](SECURITY.md).
