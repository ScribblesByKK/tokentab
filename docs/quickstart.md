# Quickstart

You need one machine to host Tokentab (your laptop is fine) and, optionally, SSH access to the others.

## Docker (recommended)

The image is published on GitHub Container Registry (`ghcr.io/scribblesbykk/tokentab`, for `linux/amd64` and `linux/arm64`).
You only need the compose file and a config, not the source:

```bash
mkdir tokentab && cd tokentab
curl -fsSLO https://raw.githubusercontent.com/ScribblesByKK/tokentab/main/docker-compose.yml
curl -fsSL  https://raw.githubusercontent.com/ScribblesByKK/tokentab/main/config.example.json -o config.json
# edit config.json: list your other machines under machines.remotes
docker compose up -d                    # pulls ghcr.io/scribblesbykk/tokentab:latest
```

`latest` follows the main branch. For a fixed version, change `image:` in `docker-compose.yml` to a release tag such as
`ghcr.io/scribblesbykk/tokentab:1.0.0`. To build the image yourself instead, clone the repository and run
`docker build -t ghcr.io/scribblesbykk/tokentab:latest .` and then `docker compose up -d --pull never`.

Open <http://127.0.0.1:8791>. With no data yet, the first sync starts by itself and the header shows it working.

The compose file runs the container as your user with a read-only root filesystem and no capabilities. It mounts
`~/.ssh` and your local agent logs read-only, and uses host networking so SSH resolves names exactly as your shell does
(Tailscale MagicDNS, mDNS, `/etc/hosts`).

To change the timezone or add extra folders (so git remotes can be looked up for projects outside `~/.claude`), create
a git-ignored `docker-compose.override.yml`:

```yaml
services:
  tokentab:
    environment:
      - TZ=Europe/Berlin
    volumes:
      - ${HOME}/code:${HOME}/code:ro
```

## Without Docker

You need Python 3.10 or newer, `git` and an OpenSSH client. Node.js is needed once, to build the page.

**Linux (systemd) or macOS (launchd):**

```bash
git clone https://github.com/ScribblesByKK/tokentab.git
cd tokentab
bash scripts/setup.sh --systemd     # or --launchd on macOS
```

The script builds the page, writes `config.json` from the example, runs a first collection and installs a user service
that serves on `127.0.0.1:8791` and refreshes daily at 06:00. Without a flag it only builds and collects, and tells you how
to start the server by hand.

**Windows:**

```powershell
git clone https://github.com/ScribblesByKK/tokentab.git
cd tokentab
npm ci; npm run build
.\scripts\setup.ps1 -InstallTask
```

`setup.ps1` without `-InstallTask` only checks that this machine is ready to be pulled from (see
[Add a machine](add-a-machine.md#windows)).

**By hand, anywhere:**

```bash
npm ci && npm run build
python3 collect.py          # collect once
python3 server.py           # http://127.0.0.1:8791 (REFRESH_HOUR=6 adds a daily refresh)
```

## Install it as an app

The dashboard is a web app you can install: "Install" in Chrome or Edge's address bar, **Share → Add to Home Screen** on
iOS. When the server cannot be reached (laptop asleep, away from your network) it still opens, shows the data it last
loaded and says how old it is. Syncing and saving to the server need the server.

Browsers only allow this on `localhost` or over HTTPS. To use it from a phone, serve Tokentab over HTTPS, for example
with [`tailscale serve`](how-it-works.md). A plain `http://` address works as before but cannot open offline.

## Add your other machines

Put their SSH names in `config.json`:

```json
{ "machines": { "local": "auto", "remotes": ["work-laptop", "mac-mini", "gaming-pc"] } }
```

Then open the sync status in the header and press **Sync now**. Each name must work as `ssh work-laptop` from the host without a password prompt; the
[next page](add-a-machine.md) shows how to set that up.

## Set what you pay

Open **Plans** in the header (or edit the `vendors` block in `config.json`). Mark each agent as a subscription with its
monthly fee, or as pay-as-you-go. This only changes the economics cards; the per-token figures do not depend on it.
See [Pricing and accuracy](pricing.md).

## Updating

Docker: `docker compose pull && docker compose up -d`. Without Docker: `git pull`, `npm ci && npm run build`, restart the
service. Your `config.json`, `cache/` and `data/` are never touched. Delete `cache/` any time to rebuild from scratch.
