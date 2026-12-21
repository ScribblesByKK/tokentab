# How it works and what it keeps

## The pipeline

```
other machines ──ssh──►  cache/<machine>/   ──►  collect.py  ──►  data/data.json  ──►  the page
 (agent log files)       (copies, kept)          (parse, price,     (the report)        (static, in
                                                  group by project)                      your browser)
this machine's logs ─────────────────────────────►
```

1. **List.** One SSH call per machine returns the size and modification time of every agent file. Symlinks are not
   followed and credential-looking names are left out.
2. **Fetch.** Only new or changed files are requested, by name, as a `tar` stream that is unpacked by Tokentab itself.
   A big session log that only grew is extended from the last byte already held. Before trusting that, 4 KB of overlap is
   re-read and compared; if it differs the whole file is fetched again.
3. **Index.** Claude Code logs are parsed once into a small SQLite index (`cache/usage-index.db`), then only from the last
   complete line on each run. A file that was rewritten, or shrank, is read again.
4. **Match repositories.** Working directories are mapped to the git remote name (`git@github.com:acme/api.git` is
   `api`), asking `git` on the machine that owns the path. Answers are remembered: known repositories are re-checked weekly,
   unknown ones daily.
5. **Price.** [ccusage](https://github.com/ryoppippi/ccusage) (pinned version) prices the usage; see
   [Pricing and accuracy](pricing.md).
6. **Write.** The report goes to `data/data.json`, which is what the page loads.

With nothing new, a four-machine sync takes a few seconds however much history there is. The remaining per-run costs
are one listing call per machine and about a second of ccusage per machine.

While a sync runs the server reads progress lines from the collector and the dashboard shows every machine's steps
(connect and list, fetch, read, match repositories, price) with counts. Those lines are only printed when the server
asks for them, so running `collect.py` by hand stays quiet.

The **Sync** button and the status next to it sit together in the top bar. The status opens a panel that stays open until
you close it: while a sync runs it shows a progress bar and one line per machine (what it is doing now), and afterwards
it keeps a one-line summary (machines synced, files and bytes moved, time taken) with a line per machine. Machines that
need attention open by themselves; click any machine to see its steps. On a phone the panel is a bottom sheet.

## What is read

Only these locations, on this machine and on each remote (under the home directory):

| Agent | Path |
|---|---|
| Claude Code | `.claude/projects` |
| Codex CLI | `.codex/sessions`, `.codex/archived_sessions` |
| Gemini CLI | `.gemini/tmp` |
| Antigravity | `.gemini/antigravity-cli/brain`, `conversation_summaries.db` |
| OpenCode | `.local/share/opencode` |
| GitHub Copilot CLI | `.copilot/session-state` |
| pi-agent | `.pi/agent/sessions` (read directly: each session gets its project from its working directory, like Claude Code's) |
| Amp, Droid, Codebuff, Hermes, Goose, Kilo and others | their session folders or databases, see `REMOTE_VENDOR_SPECS` in `collect.py` |

Never copied, even if they sit next to the logs: `auth*.json`, `*oauth*`, `*credential*`, `*secret*`, `*token*`, `*.pem`,
`*.key`, `id_*`, `.env`, and anything under `.ssh`, `.gnupg`, `.aws` or `.kube`.

The logs contain metadata about your work: session titles, branch names, working-directory paths and git remote names.
Treat `cache/` and `data/` like the logs themselves.

## What is kept

- `cache/<machine>/` holds copies of remote logs. It is an **archive**: when a host deletes an old log (Claude Code does
  after 30 days by default) the copy stays, so your history keeps growing. Tokentab never applies remote deletions.
- The machine running Tokentab is read **in place**, so its history is whatever the agent keeps. To keep Claude Code's
  transcripts longer set `cleanupPeriodDays` in `~/.claude/settings.json`.
- `data/data.json` is the computed report. `data/overrides.json` holds plan and price edits made in the page.
- Delete `cache/` to rebuild from scratch (remote logs that the host has already pruned are then gone for good).

## What is sent

Nothing. No telemetry, analytics, accounts or update checks. The only network traffic is the SSH you configure and, on first
run without Docker, a one-time `npm` download of the pinned ccusage release. The Docker image ships ccusage already.

## Network exposure

- The server listens on `127.0.0.1` only, unless you set `BIND_HOST`.
- Every request must carry a `Host` header that names this server. This blocks DNS rebinding. Names other than loopback
  must be listed in `ALLOWED_HOSTS` (for example the name your reverse proxy or `tailscale serve` uses).
- `POST` and `DELETE` must come from the page's own origin, which blocks cross-site requests.
- Binding to anything but loopback **requires** `DASHBOARD_PASSWORD` (HTTP Basic, any username); the server refuses to start
  without it. HTTP is not encrypted: use a TLS reverse proxy or a private network such as Tailscale.
- Strict `Content-Security-Policy`, `X-Frame-Options: DENY`, `nosniff`. Directory listings are off and only the built page
  is served.

**Reaching it from your phone:** the safest way is a private network. With Tailscale, run `tailscale serve` in front of
`127.0.0.1:8791` and add the machine's `*.ts.net` name to `ALLOWED_HOSTS`. Do not publish it on the open internet.

## Remote hosts

- Host names are validated (no leading `-`, no spaces or shell characters), `ssh` runs with `BatchMode=yes`, no agent
  forwarding and all forwardings cleared, and `--` ends the options before the host name.
- Directories are never copied with `scp -r`, which follows symlinks (a link to `~/.ssh` would be copied; a loop would
  fill the disk). The `tar` stream is unpacked by hand: only regular files and directories, no absolute or `..` names,
  no links of any kind.
- A pull stops after 2 GB (`PULL_MAX_MB`), 500,000 files or 10 minutes. Files that arrived are kept and the rest resumes
  next time.
- Logs are parsed as data (JSON, SQLite) and never executed. A host you do not trust can still show whatever numbers it
  likes.

The full threat model is in [SECURITY.md](https://github.com/ScribblesByKK/tokentab/blob/main/SECURITY.md).
