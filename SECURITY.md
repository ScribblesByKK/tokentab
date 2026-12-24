# Security

Tokentab is a **single-user** tool: one person tracking the machines they can already SSH into. It has no accounts,
roles or multi-tenancy, and is not designed to be exposed to the internet.

## What it reads, stores and sends

- **Reads** coding-agent logs on this machine and, over SSH, on the hosts you list in `config.json`
  (Claude Code, Codex, Gemini CLI, Antigravity and other agents that `ccusage` supports). Those logs contain
  prompts' metadata: session titles, branch names, working-directory paths and git remote names.
- **Stores** copies of the remote logs in `cache/<host>/` and the computed report in `data/data.json`. Both stay on
  your disk. Treat them like the logs themselves.
- **Sends nothing anywhere.** No telemetry, no analytics, no accounts, no update checks. The only outbound traffic is
  the SSH/SCP you configure and, on first run, a one-time `npm` download of the pinned `ccusage` release.

## Network exposure

- The server binds to `127.0.0.1` by default.
- Every request must carry a `Host` header naming this server (blocks DNS rebinding). Add names with `ALLOWED_HOSTS`.
- State-changing requests (`POST`/`DELETE`) must come from the dashboard's own origin (blocks CSRF).
- Binding to any non-loopback address **requires** `DASHBOARD_PASSWORD` (HTTP Basic, any username); the server refuses to
  start otherwise. HTTP is not encrypted: put it behind a TLS reverse proxy or a private network such as Tailscale.
- Responses carry a strict `Content-Security-Policy`, `X-Frame-Options: DENY` and `nosniff`; directory listings are off and
  only `dist/` is ever served.

- Offline use keeps a copy of the report (`data.json`) in the browser's storage on each device that has opened the
  dashboard over `localhost` or HTTPS. It can be read on that device without `DASHBOARD_PASSWORD` while the server is
  unreachable. Clearing the site's data in the browser removes it.

## Remote hosts

- Hosts must be plain SSH aliases or DNS names (`[A-Za-z0-9._-]`, not starting with `-`). Anything else is ignored, so a
  hostile entry can neither inject ssh options nor escape `cache/`.
- `ssh`/`scp` run with `BatchMode=yes`, no agent forwarding and all forwardings cleared, with `--` before the host.
- **Directories are pulled as a `tar` stream, never with `scp -r`**, because `scp -r` follows symlinks (a link to `~/.ssh`
  would be copied into the cache; a symlink loop fills the disk). The stream is unpacked by hand: only regular files and
  directories are created, names that are absolute, contain `..` or are malformed are dropped, and nothing is ever
  linked. A pull is aborted past 2 GB (`PULL_MAX_MB`), 500,000 files or 10 minutes; files that already arrived are kept
  and the rest resumes on the next sync.
- **Syncs are incremental.** One listing call per host returns the size and modification time of each agent file (it
  does not follow symlinks and leaves out credential-looking names), and only new or changed files are requested, by
  name. A large `.jsonl` log that merely grew is extended from the last byte already held, after re-reading 4 KB of
  overlap to prove the file was appended to rather than rewritten. The cache is an archive: files the host later
  deletes (Claude Code prunes old transcripts after 30 days by default) stay in `cache/`.
- Credential-looking files (`auth*.json`, `*oauth*`, `*credential*`, `*secret*`, `*token*`, `*.pem`, `*.key`, `id_*`,
  `.env`, anything under `.ssh`/`.gnupg`/`.aws`/`.kube`) are never written to the cache, even if an agent keeps them
  next to its session logs. Incremental syncs never request them; the very first whole-directory pull may stream them
  over the encrypted SSH channel before they are discarded.
- Use a dedicated SSH key for this tool (not your main one) so you can revoke it independently. A forced-command key
  does not work here, because the collector runs short shell commands and `scp` on the remote.
- A remote that you do not fully trust can still feed crafted log files into the collector. Logs are parsed as data
  (JSON/SQLite) and never executed, but a malicious host can of course show whatever numbers it likes. Single SQLite
  files (and their `-wal`/`-shm` sidecars) are copied with `scp` under the same size cap.

## Docker

The image runs as a non-root user, the compose file uses a read-only root filesystem, drops all capabilities and mounts
`~/.ssh` and the agent logs read-only. Note that anything in the container can use the mounted SSH keys: run only the
published image or one you built yourself.

## Reporting a vulnerability

Open a private security advisory on the GitHub repository (Security tab → "Report a vulnerability"), or email the
maintainer. Please do not open a public issue for security problems.
