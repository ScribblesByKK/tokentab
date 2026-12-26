import { useEffect, useState } from 'react'
import { Check, Copy, Download, Loader2, Radar, Server, Terminal, X } from 'lucide-react'
import { downloadText } from '../utils/format'
import { DEMO } from '../demo/flag'

interface DiscoveredHost {
  host: string
  isLocal: boolean
  reachable: boolean
  os: string
  vendors: string[]
  inConfig: boolean
}

interface DiscoverResponse {
  local: string
  configuredRemotes: string[]
  hosts: DiscoveredHost[]
}

interface SetupModalProps {
  open: boolean
  onClose: () => void
  onTriggerSync: () => void
  refreshing: boolean
}

type PlatformTab = 'docker' | 'linux' | 'macos' | 'windows'

const SNIPPETS: Record<PlatformTab, { title: string; note: string; code: string }> = {
  docker: {
    title: 'Docker Compose (recommended)',
    note: 'Self-scheduling via REFRESH_HOUR=6. Uses network_mode: host so Tailscale MagicDNS works unchanged.',
    code: `mkdir tokentab && cd tokentab
curl -fsSLO https://raw.githubusercontent.com/ScribblesByKK/tokentab/main/docker-compose.yml
curl -fsSL https://raw.githubusercontent.com/ScribblesByKK/tokentab/main/config.example.json -o config.json
docker compose up -d`,
  },
  linux: {
    title: 'Linux (systemd user timer)',
    note: 'Runs server.py on 127.0.0.1:8791 and auto-syncs daily at 06:00 via systemd user timer.',
    code: `git clone https://github.com/ScribblesByKK/tokentab.git
cd tokentab
bash scripts/setup.sh --systemd`,
  },
  macos: {
    title: 'macOS (launchd)',
    note: 'If hosting the dashboard on a Mac. Remote Macs need NO script — just Remote Login (SSH) enabled.',
    code: `git clone https://github.com/ScribblesByKK/tokentab.git
cd tokentab
bash scripts/setup.sh --launchd`,
  },
  windows: {
    title: 'Windows (OpenSSH check / optional Task Scheduler)',
    note: 'Remote Windows PCs only need OpenSSH Server enabled so the host can pull logs over SSH.',
    code: `# Verify OpenSSH Server (run in elevated PowerShell):
./scripts/setup.ps1

# Or also register daily 06:00 refresh + dashboard if hosting on Windows:
./scripts/setup.ps1 -InstallTask`,
  },
}

function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      // ignore
    }
  }
  return (
    <button
      onClick={copy}
      className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 hover:bg-stone-100 dark:hover:bg-stone-800 text-[11px] font-medium cursor-pointer"
    >
      {copied ? <Check className="w-3 h-3 text-emerald-500" /> : <Copy className="w-3 h-3" />}
      {copied ? 'Copied' : label}
    </button>
  )
}

export function SetupModal({ open, onClose, onTriggerSync, refreshing }: SetupModalProps) {
  const [platform, setPlatform] = useState<PlatformTab>('docker')
  const [scanning, setScanning] = useState(false)
  const [scanError, setScanError] = useState('')
  const [discover, setDiscover] = useState<DiscoverResponse | null>(null)
  const [selectedRemotes, setSelectedRemotes] = useState<string[]>([])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null

  const runDiscover = async () => {
    if (DEMO) {
      setScanError('Scanning your ssh config only works in a real install (it needs the local server).')
      return
    }
    setScanning(true)
    setScanError('')
    try {
      const res = await fetch('./api/discover', { cache: 'no-store' })
      if (!res.ok) throw new Error(`HTTP ${res.status} — requires server.py`)
      const data: DiscoverResponse = await res.json()
      setDiscover(data)
      setSelectedRemotes(
        data.hosts.filter(h => !h.isLocal && (h.inConfig || h.reachable)).map(h => h.host),
      )
    } catch (e) {
      setScanError(e instanceof Error ? e.message : String(e))
    } finally {
      setScanning(false)
    }
  }

  const toggleRemote = (host: string) => {
    setSelectedRemotes(prev => (prev.includes(host) ? prev.filter(h => h !== host) : [...prev, host]))
  }

  const generatedConfig = JSON.stringify(
    {
      machines: {
        local: 'auto',
        remotes: selectedRemotes,
      },
      vendors: {
        claude: { label: 'Claude Code', color: '#d97706', plan: 'Pro', monthlyFee: 20, billing: 'subscription', enabled: true },
        antigravity: { label: 'Antigravity', color: '#3b82f6', plan: 'Google AI Pro', monthlyFee: 20, billing: 'subscription', enabled: true },
        gemini: { label: 'Gemini CLI', color: '#6366f1', plan: 'Shared', monthlyFee: 0, billing: 'subscription', enabled: true },
        codex: { label: 'Codex CLI', color: '#10b981', plan: 'Plus', monthlyFee: 20, billing: 'subscription', enabled: true },
        copilot: { label: 'GitHub Copilot', color: '#8b5cf6', plan: 'Pro', monthlyFee: 10, billing: 'subscription', enabled: true },
        opencode: { label: 'OpenCode', color: '#14b8a6', plan: 'PAYG', monthlyFee: 0, billing: 'payg', enabled: true },
      },
      customPricing: { models: {} },
      since: null,
      projectAliases: {},
    },
    null,
    2,
  )

  const cur = SNIPPETS[platform]

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="fixed inset-0 bg-black/45 backdrop-blur-[1px]" onClick={onClose} />
      <div className="relative w-full max-w-2xl max-h-[88vh] rounded-2xl border border-stone-200 dark:border-stone-800 bg-white dark:bg-stone-950 shadow-2xl flex flex-col overflow-hidden">
        <div className="px-5 py-4 border-b border-stone-200 dark:border-stone-800 flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold flex items-center gap-2">
              <Terminal className="w-4 h-4 text-amber-500" />
              Setup & Host Discovery
            </h2>
            <p className="text-xs text-stone-500 dark:text-stone-400">
              Pull-based model: remote machines need zero scripts or timers — only SSH access.
            </p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-stone-100 dark:hover:bg-stone-800 cursor-pointer">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs">
          {/* Step 1: Auto-detect hosts & vendors */}
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-stone-400">
                  1. Detect hosts & agents (read-only SSH probe)
                </h3>
                <p className="text-stone-500 dark:text-stone-400 mt-0.5">
                  Reads <code>~/.ssh/config</code> and probes each reachable host for Claude Code, Codex CLI, Gemini CLI, Copilot CLI, OpenCode, Antigravity, pi-agent and other supported agents.
                </p>
              </div>
              <button
                onClick={runDiscover}
                disabled={scanning}
                className="inline-flex items-center gap-1.5 h-9 px-3 rounded-lg bg-stone-900 dark:bg-amber-500 text-white dark:text-stone-950 font-medium cursor-pointer disabled:opacity-60"
              >
                {scanning ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Radar className="w-3.5 h-3.5" />}
                {scanning ? 'Scanning…' : 'Scan SSH hosts'}
              </button>
            </div>

            {scanError && (
              <div className="p-2.5 rounded-lg border border-rose-300 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/30 text-rose-700 dark:text-rose-300">
                {scanError}
              </div>
            )}

            {discover && (
              <div className="rounded-xl border border-stone-200 dark:border-stone-800 divide-y divide-stone-100 dark:divide-stone-800">
                {discover.hosts.map(h => {
                  const checked = h.isLocal || selectedRemotes.includes(h.host)
                  return (
                    <div key={h.host} className="p-2.5 flex items-center justify-between gap-3">
                      <label className="inline-flex items-center gap-2.5 min-w-0 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={h.isLocal}
                          onChange={() => toggleRemote(h.host)}
                          className="accent-amber-500"
                        />
                        <Server className="w-3.5 h-3.5 text-stone-400 shrink-0" />
                        <div className="min-w-0">
                          <div className="font-medium flex items-center gap-1.5 flex-wrap">
                            <span>{h.host}</span>
                            {h.isLocal && (
                              <span className="px-1.5 py-0.2 rounded text-[9px] bg-stone-100 dark:bg-stone-800 text-stone-500">local</span>
                            )}
                            <span
                              className={`px-1.5 py-0.2 rounded-full text-[9px] font-medium ${
                                h.reachable
                                  ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300'
                                  : 'bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300'
                              }`}
                            >
                              {h.reachable ? h.os : 'unreachable'}
                            </span>
                            {h.inConfig && (
                              <span className="text-[10px] text-stone-400">in config.json</span>
                            )}
                          </div>
                        </div>
                      </label>
                      <div className="flex items-center gap-1 flex-wrap justify-end">
                        {h.vendors.length === 0 ? (
                          <span className="text-[10px] text-stone-400">no agent dirs</span>
                        ) : (
                          h.vendors.map(v => (
                            <span key={v} className="px-1.5 py-0.5 rounded bg-stone-100 dark:bg-stone-800 text-[10px] font-medium">
                              {v}
                            </span>
                          ))
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>
            )}

            {discover && (
              <div className="flex items-center justify-between gap-2 pt-1">
                <span className="text-stone-500">
                  Selected remotes: <strong className="text-stone-800 dark:text-stone-200">{selectedRemotes.join(', ') || 'none'}</strong>
                </span>
                <div className="flex items-center gap-1.5">
                  <CopyButton text={generatedConfig} label="Copy config.json" />
                  <button
                    onClick={() => downloadText('config.json', generatedConfig, 'application/json')}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 hover:bg-stone-100 dark:hover:bg-stone-800 text-[11px] font-medium cursor-pointer"
                  >
                    <Download className="w-3 h-3" />
                    Download
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Step 2: Platform Setup Instructions */}
          <div className="space-y-3 pt-4 border-t border-stone-100 dark:border-stone-800">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-stone-400">
              2. Fresh Setup by Platform
            </h3>
            <div className="inline-flex p-0.5 rounded-lg bg-stone-100 dark:bg-stone-900 border border-stone-200/80 dark:border-stone-800">
              {([
                ['docker', 'Docker'],
                ['linux', 'Linux'],
                ['macos', 'macOS'],
                ['windows', 'Windows'],
              ] as [PlatformTab, string][]).map(([id, label]) => (
                <button
                  key={id}
                  onClick={() => setPlatform(id)}
                  className={`px-3 py-1 rounded-md font-medium transition cursor-pointer ${
                    platform === id
                      ? 'bg-white dark:bg-stone-800 text-stone-900 dark:text-white shadow-xs'
                      : 'text-stone-500 dark:text-stone-400'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            <div className="rounded-xl border border-stone-200 dark:border-stone-800 bg-stone-50 dark:bg-stone-900/60 p-3.5 space-y-2">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="font-semibold text-stone-800 dark:text-stone-100">{cur.title}</div>
                  <div className="text-stone-500 dark:text-stone-400 mt-0.5">{cur.note}</div>
                </div>
                <CopyButton text={cur.code} />
              </div>
              <pre className="p-3 rounded-lg bg-stone-900 text-stone-100 text-[11px] overflow-x-auto leading-relaxed">
                <code>{cur.code}</code>
              </pre>
            </div>
          </div>
        </div>

        <div className="px-5 py-3 border-t border-stone-200 dark:border-stone-800 flex items-center justify-between text-xs">
          <button
            onClick={onTriggerSync}
            disabled={refreshing}
            className="inline-flex items-center gap-1.5 h-9 px-3 rounded-lg bg-stone-900 dark:bg-amber-500 text-white dark:text-stone-950 font-medium cursor-pointer disabled:opacity-60"
          >
            {refreshing && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            {refreshing ? 'Syncing…' : 'Sync now'}
          </button>
          <button
            onClick={onClose}
            className="h-9 px-3 rounded-lg border border-stone-200 dark:border-stone-700 hover:bg-stone-100 dark:hover:bg-stone-800 cursor-pointer"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  )
}
