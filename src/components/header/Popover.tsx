import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react'
import { createPortal } from 'react-dom'

export function useMediaQuery(query: string): boolean {
  const [match, setMatch] = useState(() => window.matchMedia?.(query).matches ?? false)
  useEffect(() => {
    const mq = window.matchMedia?.(query)
    if (!mq) return
    const on = () => setMatch(mq.matches)
    on()
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [query])
  return match
}

export const DESKTOP = '(min-width: 768px)'

interface PopoverProps {
  open: boolean
  onClose: () => void
  /** the button that opens it: the popover hangs under it on wide screens and focus returns to it on close */
  anchorRef: RefObject<HTMLElement | null>
  label: string
  /** width on wide screens, in px */
  width?: number
  children: ReactNode
}

/**
 * A popover under its button on wide screens, a bottom sheet on phones. Rendered into <body> because the sticky header's
 * blur would otherwise make it the containing block of anything position:fixed inside it.
 */
export function Popover({ open, onClose, anchorRef, label, width = 384, children }: PopoverProps) {
  const desktop = useMediaQuery(DESKTOP)
  const panelRef = useRef<HTMLDivElement>(null)
  // Callers pass inline arrows; keep the latest in a ref so the effect below does not rerun (and refocus) on every render.
  const closeRef = useRef(onClose)
  closeRef.current = onClose
  const [pos, setPos] = useState<{ top: number; right: number } | null>(null)

  useLayoutEffect(() => {
    if (!open || !desktop) return
    const place = () => {
      const r = anchorRef.current?.getBoundingClientRect()
      if (r) setPos({ top: r.bottom + 8, right: Math.max(8, window.innerWidth - r.right) })
    }
    place()
    window.addEventListener('resize', place)
    return () => window.removeEventListener('resize', place)
  }, [open, desktop, anchorRef])

  useEffect(() => {
    if (!open) return
    const anchor = anchorRef.current
    panelRef.current?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeRef.current()
    }
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node
      if (panelRef.current?.contains(t) || anchor?.contains(t)) return
      if (desktop) closeRef.current()
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('mousedown', onDown)
    if (!desktop) document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('mousedown', onDown)
      document.body.style.overflow = ''
      anchor?.focus({ preventScroll: true })
    }
  }, [open, desktop, anchorRef])

  if (!open) return null
  const surface = 'border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 text-stone-900 dark:text-stone-100 shadow-2xl'
  return createPortal(
    <>
      {!desktop && <div className="fixed inset-0 z-40 bg-black/50" onClick={onClose} aria-hidden="true" />}
      <div
        ref={panelRef}
        role="dialog"
        aria-label={label}
        aria-modal={!desktop}
        tabIndex={-1}
        data-popover
        className={
          desktop
            ? `fixed z-50 rounded-xl border ${surface} overflow-y-auto outline-none`
            : `fixed z-50 inset-x-0 bottom-0 max-h-[85dvh] overflow-y-auto rounded-t-2xl border-t ${surface} outline-none pb-[max(1rem,env(safe-area-inset-bottom))]`
        }
        style={desktop && pos ? { top: pos.top, right: pos.right, width, maxHeight: `calc(100dvh - ${pos.top + 16}px)` } : undefined}
      >
        {!desktop && <div className="mx-auto mt-2 mb-1 h-1 w-10 rounded-full bg-stone-300 dark:bg-stone-700" aria-hidden="true" />}
        {children}
      </div>
    </>,
    document.body,
  )
}
