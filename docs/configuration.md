# Configuration reference

## `config.json`

Copy `config.example.json` to `config.json` (Docker mounts it read-only). Edits to plans and rates made in the page are
stored separately in `data/overrides.json` and win over this file.

| Key | Meaning |
|---|---|
| `machines.local` | Name shown for this machine. `"auto"` uses the host name. |
| `machines.remotes` | SSH names to pull from. Letters, digits, `.`, `_`, `-`; invalid names are ignored. |
| `vendors.<id>` | Per agent: `label`, `color`, `plan` (text), `monthlyFee` (USD), `billing` (`subscription` or `payg`), `enabled` (default `true`; `false` hides an agent that has no data. Agents with data are always shown). |
| `customPricing.models.<model>` | USD per million tokens: `input`, `output`, `cacheRead`, `cacheWrite`. Only for models with no published price. |
| `since` | `null` for all history, or `"YYYYMMDD"` to ignore older usage. |
| `projectAliases` | Rename projects: `{ "api": "Billing API" }`. Keys can be a repository name or a raw project folder name. |

Agent ids: `claude`, `codex`, `gemini`, `copilot`, `opencode`, `antigravity`, `amp`, `droid`, `codebuff`, `hermes`, `pi`,
`goose`, `kilo`, `kimi`, `qwen`, `openclaw`, `grok`, `zcode`, `cline`, `dsh`. An agent that is detected but missing from
`vendors` is shown with defaults.

## Environment variables

Server:

| Variable | Default | Meaning |
|---|---|---|
| `BIND_HOST` | `127.0.0.1` | Address to listen on. Anything else needs `DASHBOARD_PASSWORD`. |
| `PORT` | `8791` | Port. |
| `DASHBOARD_PASSWORD` | unset | HTTP Basic password (any username). Required when not on loopback. |
| `ALLOWED_HOSTS` | unset | Extra `Host` header names to accept, comma separated (reverse proxy, `*.ts.net`). |
| `REFRESH_HOUR` | unset | 0 to 23: refresh daily at this local hour. |
| `REFRESH_ON_START` | unset | `true`: sync on start if there is no `data.json` yet. |
| `EXTRA_PATH` | unset | Directories put in front of `PATH` for the collector (for `npx` and `ccusage`). |
| `TZ` | system | Time zone for days and hours (set it in Docker). |

Collector:

| Variable | Default | Meaning |
|---|---|---|
| `CONFIG_PATH` | `./config.json` | Config file. |
| `CACHE_DIR` | `./cache` | Copies of remote logs, the usage index and the git-origin memory. |
| `DIST_DATA_PATH` | `./dist/data.json` | Where the report is written for the server. |
| `PUBLIC_DATA_PATH` | `./public/data.json` | Second copy for `npm run dev`. |
| `OVERRIDES_PATH` | next to `PUBLIC_DATA_PATH` | Plan and price edits made in the page. |
| `PULL_MAX_MB` | `2048` | Abort a pull after this many megabytes. |
| `CCUSAGE_VERSION` | `20.1.4` | ccusage release to use when it has to be fetched with `npx`. |

In Docker the compose file sets the paths to `/app/config.json`, `/app/cache` and `/app/data`.

## Files

| Path | What | Safe to delete? |
|---|---|---|
| `cache/<machine>/` | Copies of remote logs: your long-term archive. | Only if you accept losing logs the hosts have since pruned. |
| `cache/usage-index.db` | Parsed Claude events. | Yes; rebuilt on the next sync. |
| `cache/origins.json` | Git remote lookups. | Yes. |
| `cache/<machine>/.tokentab/sync-state.json` | What was last pulled. | Yes; the next sync re-checks every file. |
| `data/data.json` | The report. | Yes; the next sync rewrites it. |
| `data/overrides.json` | Plan and price edits from the page. | Deleting it resets them. |
