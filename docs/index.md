# Tokentab

**What your AI coding agents cost, across every machine you use.**

Tokentab is a small dashboard you run yourself. It reads the session logs that coding agents already keep
(Claude Code, Codex CLI, Gemini CLI, GitHub Copilot CLI, OpenCode, Antigravity and about a dozen more), pulls them from
your other computers over SSH, and shows what that usage would cost at API prices: per day, project, model, machine and
session. If you pay a flat subscription instead, it shows what the plan is worth to you.

It sends nothing anywhere. There are no accounts, no telemetry and no cloud. Your logs, the copies it keeps and the
report all stay on disk on the machine that runs it.

![Overview, dark theme](img/tokentab-overview-dark.png)

## What you get

- **One number per day, per machine, per project.** Projects are named after the git remote, so a repo checked out on
  three machines (and its deleted worktrees) is one project.
- **Plan economics.** Subscription fees against the API-equivalent value you used: how much the plan saved you, or whether
  it is time to change plans.
- **Outcomes.** Where this month is heading, as a band (P25, P50, P75 of your own daily pace) or a straight line.
- **Activity.** A 26-week heatmap, the busiest hours of the week, cache hit rate and what prompt caching saved.
- **Sessions.** The most expensive sessions with their titles, branches and worktrees.
- **Syncs that stay fast.** Only new bytes are pulled and parsed, so the tenth month costs the same as the first.

![Sync status, light theme](img/tokentab-syncing-light.png)

## Try it without installing anything

The [live demo](demo/index.html) is the real dashboard on invented data. Open the sync status in the header and press **Sync now** to watch a made-up run.

## Where to go next

1. [Quickstart](quickstart.md): running in five minutes.
2. [Add a machine](add-a-machine.md): Linux, macOS and Windows over SSH.
3. [How it works and what it keeps](how-it-works.md): the privacy and security story in full.
4. [Pricing and accuracy](pricing.md): what the dollar figures mean and where they can be wrong.
5. [Configuration reference](configuration.md): `config.json` and environment variables.
6. [Troubleshooting](troubleshooting.md).

## Scope

Tokentab is for one person tracking the machines they can already log into. It is not multi-user, has no roles, and is not
meant to face the internet. See [How it works](how-it-works.md#network-exposure) for how to reach it from your phone
safely.
