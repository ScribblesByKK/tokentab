# Add a machine

Tokentab pulls logs from other computers over SSH. The other computer needs **nothing installed**: just an SSH server,
your key authorised on it, and `tar` (built into Linux, macOS and Windows 10 and later).

The host that runs Tokentab needs to be able to run, without any prompt:

```bash
ssh <name> true
```

## 1. Make `ssh <name>` work

Add an entry to `~/.ssh/config` on the host (this is the file Tokentab and its **Setup** window read):

```
Host work-laptop
    HostName 192.168.1.40        # or a MagicDNS / DNS name
    User me
    IdentityFile ~/.ssh/tokentab_ed25519
```

Create a dedicated key, so you can revoke it without touching your main one:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/tokentab_ed25519 -C tokentab
ssh-copy-id -i ~/.ssh/tokentab_ed25519.pub work-laptop      # or paste it into authorized_keys yourself
ssh work-laptop true && echo works
```

Tokentab runs ssh with `BatchMode=yes`, so it will never ask for a password and never hangs on a prompt. Two things
therefore have to be done once by hand: the key must be accepted, and the host key must already be in `known_hosts`
(running `ssh work-laptop true` once and answering `yes` does that).

> A forced-command key (`command="..."` in `authorized_keys`) does not work: the collector runs short shell commands and
> `tar` on the remote.

Names must be plain aliases or DNS names (letters, digits, `.`, `_`, `-`). Anything else in `config.json` is ignored.

## 2. List it

```json
{ "machines": { "local": "auto", "remotes": ["work-laptop"] } }
```

Or open **Setup** in the dashboard: it reads your `~/.ssh/config`, probes each host and shows which agents it found.
Then open the sync status in the header and press **Sync now**.

## Linux

Nothing to do beyond SSH. Agent folders are looked up under `$HOME` (for example `~/.claude/projects`,
`~/.codex/sessions`, `~/.local/share/opencode`).

## macOS

Turn on **System Settings → General → Sharing → Remote Login**. macOS ships `bsdtar`, which works.

## Windows

1. Install and start OpenSSH Server (elevated PowerShell):

   ```powershell
   Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
   Start-Service sshd; Set-Service sshd -StartupType Automatic
   ```

2. Put your public key in `C:\ProgramData\ssh\administrators_authorized_keys` if the account is an administrator,
   otherwise in `%USERPROFILE%\.ssh\authorized_keys`.
3. **Make PowerShell the SSH shell.** Tokentab asks Windows hosts questions in PowerShell, so the OpenSSH default shell must
   be PowerShell (Windows PowerShell 5.1 and 7 both work):

   ```powershell
   New-ItemProperty -Path "HKLM:\SOFTWARE\OpenSSH" -Name DefaultShell `
     -Value "C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" -PropertyType String -Force
   ```

4. Check it from the host: `ssh gaming-pc 'echo $PSVersionTable.PSVersion.Major'` should print a number.

`scripts/setup.ps1` run on the Windows machine checks the service, `tar.exe` and which agent folders exist.

## What gets copied

Only the known agent folders listed in [How it works](how-it-works.md#what-is-read), as regular files, into
`cache/<name>/`. Credential-looking files are never written. Symlinks and junctions are never followed.

## Sleeping machines

A machine that is off at 06:00 shows as unreachable for that run and the others are unaffected. Nothing is lost: the pull
is incremental, so the next sync that finds it awake fetches everything it missed. Run a sync after waking it.

## Something is wrong

See [Troubleshooting](troubleshooting.md#a-machine-shows-unreachable).
