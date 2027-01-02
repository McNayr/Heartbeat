/** Holds an open theme panel, and gives the focus back when a panel that had it closes. */
import { useLayoutEffect, useRef, type ReactNode, type RefObject } from 'react'

interface Props {
  children: ReactNode
  /** Takes the focus back when a panel that had it closes. */
  returnTo: RefObject<HTMLElement | null>
}

export function ThemePanelLayer({ children, returnTo }: Props) {
  const layer = useRef<HTMLDivElement>(null)
  const hadFocus = useRef(false)

  useLayoutEffect(() => {
    const panel = layer.current!
    const target = returnTo.current
    if (panel.contains(document.activeElement)) hadFocus.current = true
    return () => {
      // After the removal, if the focus fell to <body> with it. StrictMode's trial unmount leaves the panel in place.
      queueMicrotask(() => {
        if (!panel.isConnected && hadFocus.current && (!document.activeElement || document.activeElement === document.body)) target?.focus()
      })
    }
  }, [returnTo])

  // No box of its own: the panel inside is placed against the dropdown.
  return (
    <div
      ref={layer}
      className="contents"
      data-over-ask
      onFocus={() => (hadFocus.current = true)}
      // The panel's Escape stops here, or the page's own listener would close what lies behind it too.
      onKeyDown={(e) => {
        if (e.key === 'Escape') e.stopPropagation()
      }}
    >
      {children}
    </div>
  )
}
