# Troubleshooting

Start with the **sync status** in the header: click it to see, for every machine, which step it is on and what failed.
The same text is in `data/data.json` under `status` and `warnings`.

## A machine shows unreachable

The host could not run a command over SSH. From the machine that runs Tokentab, run exactly what it runs:

```bash
ssh -o BatchMode=yes -o ConnectTimeout=10 work-laptop true; echo $?
```

- **Permission denied (publickey):** the key is not accepted. See [Add a machine](add-a-machine.md#1-make-ssh-name-work).
- **Host key verification failed:** the host is not in `known_hosts`. Tokentab never asks questions, so connect once by
  hand and answer `yes`. In Docker, `~/.ssh` is mounted read-only, so do this on the host, not in the container.
- **Could not resolve hostname / timeout:** the name only resolves on your network. In Docker keep `network_mode: host`,
  which lets the container use your host's resolver (MagicDNS, mDNS).
- **Works in your shell but not from Docker:** the container runs as the UID in `docker-compose.yml`. Your `~/.ssh` files
  must be readable by it (`export UID GID=$(id -g)` before `docker compose up`) and `~/.ssh/config` must not be group
  writable or SSH refuses it.
- **Windows host:** the OpenSSH default shell must be PowerShell, see [Windows](add-a-machine.md#windows). If it is cmd.exe
  the listing fails and the host looks unreachable.
- **The machine is asleep.** Nothing is lost; sync again when it is awake.

## "host not allowed; set ALLOWED_HOSTS or DASHBOARD_PASSWORD"

The `Host` header of the request does not name this server. This is the protection against DNS rebinding. It happens when
you reach Tokentab through a reverse proxy, `tailscale serve`, or any name other than `localhost` / `127.0.0.1`. Add the
name:

```yaml
environment:
  - ALLOWED_HOSTS=tokentab.example.ts.net,tokentab.example.com
```

Restart the server. `401 authentication required` is different: `DASHBOARD_PASSWORD` is set, use any username and that
password.

## The server refuses to start

- **"Refusing to listen on 0.0.0.0 ... DASHBOARD_PASSWORD":** a non-loopback address needs a password. Set one, or bind
  to `127.0.0.1`.
- **"dist not found":** build the page first: `npm ci && npm run build` (the Docker image includes it).
- **"Address already in use":** something else is on port 8791. Set `PORT`.

## The page is empty or says "No usage data yet"

No sync has finished. Open the sync status in the header, press **Sync now** and watch. If it fails, the flyout shows the step and the message. Run the
collector in a terminal to see everything: `python3 collect.py`.

## An agent or a machine is missing

- Open **Setup**: it lists each host and which agents it found there. An agent is only found in the folders listed in
  [How it works](how-it-works.md#what-is-read).
- An agent that is installed but has never been used has no logs yet.
- Agents that have data are always listed. One that is configured under `vendors` but has no data is also listed, unless it has `"enabled": false`.

## A model shows "unpriced"

Its tokens are counted but its cost is not, because no public price is known. Add rates under **Plans & Pricing**. See
[Pricing and accuracy](pricing.md#when-a-price-is-missing).

## Totals differ from ccusage or from the agent's own report

Compare one agent for one day: `ccusage daily --since YYYYMMDD` on the machine itself. Expected reasons for a difference:

- The dashboard covers every machine, ccusage only the one it runs on.
- The dashboard keeps logs that the agent has since deleted; ccusage cannot see them.
- A model with a custom rate, or an unpriced one.
- Different time zones. The dashboard groups by the time zone it runs in.

If one agent on one machine on one day still disagrees by more than rounding, please open an issue with the two numbers.

## History looks short

On the machine that runs Tokentab, history is what the agent keeps. Claude Code deletes transcripts after 30 days unless you
raise `cleanupPeriodDays` in `~/.claude/settings.json`. Remote machines are archived into `cache/` as they are synced, so
their history only grows. Sync soon after installing, before more is pruned.

## The first sync is slow, or stopped part-way

The first pull of a machine with a lot of history is the only slow one: a pull is capped at 2 GB, 500,000 files and ten minutes
(`PULL_MAX_MB`). Files that arrived are kept, and the next sync carries on where it stopped. After that, a sync only moves what
changed.

## A sync is slow even though nothing changed

Each machine costs one listing call and about a second of pricing. If one host takes much longer, run the `ssh` test above
and time it: a slow login (reverse DNS, a heavy shell profile) is paid on every call.

## Start over

- Rebuild the index only: delete `cache/usage-index.db`.
- Re-check every remote file: delete `cache/<machine>/.tokentab/`.
- Forget plans and rates edited in the page: delete `data/overrides.json`.
- Everything: delete `cache/` and `data/`. Remote logs that the host has already pruned cannot be recovered afterwards.

## Still stuck

Open an issue with the output of `python3 collect.py` (it prints counts, totals and file names, not log contents) and your OS. Do not
attach `data.json` or anything from `cache/` unless you have read it: it contains your project and branch names.
