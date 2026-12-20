// A made-up sync for the demo's Sync button, so the machine flyout shows what a real one reports.
import type { LiveSync, StepState } from '../types'

interface Script { machine: string; remote: boolean; files: number; fetch: string; index: string; origins: string; price: string }

const SCRIPT: Script[] = [
  { machine: 'dev-box', remote: false, files: 0, fetch: '', index: '1 grown · 212 KB read', origins: '2 new paths checked, 41 already known', price: 'Priced 3 agents: claude, opencode, gemini' },
  { machine: 'studio-mac', remote: true, files: 2184, fetch: '3 new, 2 extended · 1.4 MB · 2,179 unchanged', index: '3 new logs, 2 grown · 1.4 MB read', origins: '1 new path checked, 57 already known', price: 'Priced 3 agents: claude, codex, copilot' },
  { machine: 'work-laptop', remote: true, files: 913, fetch: '1 extended · 96 KB · 912 unchanged', index: '1 grown · 96 KB read', origins: '0 new paths checked, 23 already known', price: 'Priced 3 agents: claude, copilot, codex' },
  { machine: 'travel-air', remote: true, files: 388, fetch: 'Up to date (388 files checked, nothing new)', index: 'No new log data (61 logs checked)', origins: '0 new paths checked, 9 already known', price: 'Priced 2 agents: claude, gemini' },
]

const sleep = (ms: number) => new Promise(r => setTimeout(r, ms))

export async function runDemoSync(onLive: (l: LiveSync) => void, onNote: (n: string) => void, pace = 1): Promise<void> {
  const steps: Record<string, Record<string, StepState>> = {}
  const machines = SCRIPT.map(s => s.machine)
  const push = () => onLive({ running: true, machines, steps: JSON.parse(JSON.stringify(steps)) })
  const set = (m: string, k: string, st: StepState) => {
    (steps[m] ??= {})[k] = st
    push()
  }
  onNote('Starting sync…')
  push()
  for (const s of SCRIPT) {
    if (s.remote) {
      onNote(`${s.machine}: connecting`)
      set(s.machine, 'list', { status: 'running', detail: 'Connecting and listing files' })
      await sleep(550 * pace)
      set(s.machine, 'list', { status: 'done', detail: `${s.files.toLocaleString()} files on Unix host` })
      onNote(`${s.machine}: fetching`)
      for (let i = 1; i <= 3; i++) {
        set(s.machine, 'fetch', { status: 'running', detail: i === 1 ? 'Comparing with what is already cached' : 'Claude Code: .claude/projects', n: i - 1, of: 3 })
        await sleep(260 * pace)
      }
      set(s.machine, 'fetch', { status: 'done', detail: s.fetch })
    }
    onNote(`${s.machine}: reading logs`)
    set(s.machine, 'index', { status: 'running', detail: 'Reading new log data' })
    await sleep(380 * pace)
    set(s.machine, 'index', { status: 'done', detail: s.index })
    set(s.machine, 'origins', { status: 'running', detail: 'Matching working directories to git repositories' })
    await sleep(220 * pace)
    set(s.machine, 'origins', { status: 'done', detail: s.origins })
    set(s.machine, 'price', { status: 'running', detail: 'Pricing usage with ccusage' })
    await sleep(300 * pace)
    set(s.machine, 'price', { status: 'done', detail: s.price })
  }
  set('*', 'write', { status: 'running', detail: 'Writing the report' })
  await sleep(300 * pace)
  set('*', 'write', { status: 'done', detail: '1,566 daily rows, 500 sessions' })
  onLive({ running: false, machines, steps: JSON.parse(JSON.stringify(steps)) })
}
