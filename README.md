# Tokentab

**What your AI coding agents cost, across every machine you use.**

Tokentab reads the session logs that coding agents already keep (Claude Code, Codex CLI, Gemini CLI, GitHub Copilot CLI,
OpenCode, Antigravity and about a dozen more), pulls them from your other computers over SSH, and shows the API-equivalent
cost per day, project, model, machine and session, plus what your subscriptions are worth. You run it yourself and it
sends nothing anywhere.

![Tokentab overview](docs/img/tokentab-overview-dark.png)

- **Every machine in one place.** Linux, macOS and Windows hosts over SSH or Tailscale; nothing to install on them.
- **Projects by git remote.** A repository checked out on three machines, and its deleted worktrees, is one project.
- **Plan economics and outcomes.** Subscription fees against API value, and a month-end band from your own daily pace.
- **Fast however long you use it.** Only new bytes are pulled and parsed; the tenth month syncs as fast as the first.
- **Live sync status.** See each machine's steps and counts while it syncs.
- **Local and private.** No accounts, telemetry or cloud. Read-only access to a fixed list of agent folders; credential
  files are never copied.

[Live demo with invented data](https://foss.kumarakrishnan.me/tokentab/demo/) · [Documentation](https://foss.kumarakrishnan.me/tokentab/)

## Quickstart

```bash
mkdir tokentab && cd tokentab
curl -fsSLO https://raw.githubusercontent.com/ScribblesByKK/tokentab/main/docker-compose.yml
curl -fsSL https://raw.githubusercontent.com/ScribblesByKK/tokentab/main/config.example.json -o config.json
docker compose up -d                    # pulls ghcr.io/scribblesbykk/tokentab, then open http://127.0.0.1:8791
```

No Docker? `bash scripts/setup.sh --systemd` (Linux), `--launchd` (macOS) or `scripts\setup.ps1 -InstallTask` (Windows).
See the [quickstart](docs/quickstart.md).

## Documentation

- [Quickstart](docs/quickstart.md)
- [Add a machine](docs/add-a-machine.md) (Linux, macOS, Windows)
- [How it works and what it keeps](docs/how-it-works.md)
- [Pricing and accuracy](docs/pricing.md)
- [Configuration reference](docs/configuration.md)
- [Accessibility and colour](docs/accessibility.md) (dark mode, a distinct-colours chart option, what is tested)
- [Troubleshooting](docs/troubleshooting.md)
- [Security policy and threat model](SECURITY.md)

## Requirements

On the machine that hosts Tokentab: Docker, or Python 3.10+ with `git` and an OpenSSH client (Node.js once, to build the
page). On the machines you pull from: an SSH server and `tar`, which Linux, macOS and Windows 10+ already have. CI covers
Linux, macOS and Windows.

## Under the hood

Python standard library only at run time (`server.py` serves the built page; `collect.py` syncs, parses and groups), a
pinned [ccusage](https://github.com/ryoppippi/ccusage) binary for pricing, `openssh-client` and `git`. The page is
React, TypeScript, Tailwind and Recharts compiled to static files. No database server, no web server, no Node.js at run
time.

## Development

```bash
npm ci
npm run dev                 # page on :5173 using public/data.json
python3 collect.py          # writes public/data.json and dist/data.json
python3 -m unittest discover -s tests
npm test                    # pricing, demo data, sync-step logic
npm run build:demo          # the static demo: invented data, no network, into dist-demo/
```

`python -m coverage` is configured in `.coveragerc`; CI fails below 88% (currently 94%).

## License

[MIT](LICENSE)
