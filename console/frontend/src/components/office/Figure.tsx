/**
 * The Office's drawings, all inline SVG: a person at a desk (pose by status), an empty or vacant desk, the CEO's
 * desk, a visitor, the coffee machine and a plant. Every drawing is decorative (aria-hidden): the buttons around
 * them carry the words. Animated parts only move with transform/opacity (office.css).
 */
import { useId } from 'react'
import type { StaffStatus } from '../../api/types'
import { initials, looksFor, shade, type DeskDecor } from './office'

/** Where a person sits: their own desk, the boardroom table (drawn by the room), or the breakroom sofa. */
export type Setting = 'desk' | 'table' | 'sofa'

// Furniture follows the --office-* tokens (themes/themes.css). The literals left here are fixed in both modes:
// faces, what is on a screen, and small objects with a colour of their own (mugs, plants, papers, badges, lamp).
const DESK_TOP = 'var(--office-desk-top)'
const DESK_FRONT = 'var(--office-desk-front)'
const INK = '#1d2128'

const SCREEN_BG: Record<string, string> = {
  working: '#0f2a23',
  blocked: '#2e2510',
  done: '#0c2333',
  error: '#2d1016',
}

function Screen({ status }: { status: StaffStatus | 'off' }) {
  return (
    <g>
      <rect x="16" y="41.5" width="4.5" height="6.5" fill="var(--office-screen-stand)" />
      <rect x="11.5" y="46.4" width="13.5" height="2.2" rx="1.1" fill="var(--office-screen-stand)" />
      <rect x="5" y="24.5" width="26.5" height="18" rx="2.4" fill="var(--office-screen-frame)" stroke="var(--office-screen-edge)" strokeWidth="0.8" />
      <rect x="7" y="26.5" width="22.5" height="14" rx="1.1" fill={SCREEN_BG[status] ?? 'var(--office-screen-off)'} />
      {status === 'working' && (
        <g fill="#6ee7b7">
          <rect x="9" y="29" width="12" height="1.6" rx="0.8" />
          <rect x="9" y="32.2" width="8" height="1.6" rx="0.8" opacity="0.75" />
          <rect className="office-code" x="9" y="35.4" width="16" height="1.6" rx="0.8" />
        </g>
      )}
      {status === 'blocked' && (
        <g>
          <rect x="10.5" y="28.6" width="15.5" height="9.6" rx="1.2" fill="#fbbf24" opacity="0.9" />
          <rect x="12.5" y="30.6" width="10" height="1.4" rx="0.7" fill="#2e2510" />
          <rect x="12.5" y="34.4" width="4.6" height="2" rx="1" fill="#2e2510" />
          <rect x="18.8" y="34.4" width="4.6" height="2" rx="1" fill="#2e2510" />
        </g>
      )}
      {status === 'done' && <path d="M13 33.6l3.2 3.2 6.6-6.6" stroke="#7dd3fc" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round" />}
      {status === 'error' && <path d="M14.2 30l8 7.4M22.2 30l-8 7.4" stroke="#ff8fa3" strokeWidth="2" strokeLinecap="round" />}
      {(status === 'idle' || status === 'paused' || status === 'off') && <path d="M9.5 38.5l6-10" stroke="rgba(255,255,255,0.06)" strokeWidth="2" />}
    </g>
  )
}

function Decor({ decor }: { decor: DeskDecor | null }) {
  if (decor === 'mug') {
    return (
      <g>
        <rect x="71" y="41.5" width="6" height="6.5" rx="1.3" fill="#dfe4ea" />
        <ellipse cx="74" cy="41.9" rx="2.5" ry="0.8" fill="#6b4a32" />
        <path d="M77 43h1.2a1.6 1.6 0 0 1 0 3.2H77" stroke="#dfe4ea" strokeWidth="1.1" fill="none" />
      </g>
    )
  }
  if (decor === 'plant') {
    return (
      <g>
        <ellipse cx="72.4" cy="38.2" rx="1.9" ry="3.8" transform="rotate(-28 72.4 38.2)" fill="#4f9a74" />
        <ellipse cx="76.6" cy="38" rx="1.9" ry="3.9" transform="rotate(26 76.6 38)" fill="#63b189" />
        <ellipse cx="74.5" cy="36.4" rx="1.7" ry="3.9" fill="#58a67f" />
        <path d="M70.5 41.8h8l-1.2 6.2h-5.6z" fill="#a86f55" />
      </g>
    )
  }
  if (decor === 'papers') {
    return (
      <g>
        <rect x="69" y="45" width="11" height="2.8" rx="0.5" fill="#c9ced6" />
        <rect x="69.6" y="43.5" width="10" height="1.9" rx="0.4" fill="#e6e9ee" />
      </g>
    )
  }
  return null
}

function DeskFurniture({ status, decor }: { status: StaffStatus | 'off'; decor: DeskDecor | null }) {
  return (
    <g>
      <rect x="2.5" y="47" width="91" height="7" rx="2" fill={DESK_TOP} />
      <rect x="2.5" y="47" width="91" height="1.3" rx="0.65" fill="var(--office-highlight)" />
      <rect x="5" y="53.5" width="86" height="17" rx="2" fill={DESK_FRONT} />
      <rect x="5" y="53.5" width="86" height="1.6" fill="var(--office-shade)" />
      <rect x="10" y="58" width="16" height="1.2" rx="0.6" fill="var(--office-highlight)" />
      <Screen status={status} />
      <rect x="39.5" y="48" width="17" height="3.2" rx="1" fill="var(--office-keyboard)" />
      <rect x="40.5" y="48.8" width="15" height="1.6" rx="0.6" fill="var(--office-keys)" />
      <Decor decor={decor} />
    </g>
  )
}

function Chair() {
  return (
    <g>
      <rect x="33" y="15" width="30" height="35" rx="8" fill="var(--office-chair)" />
      <rect x="35.5" y="17.5" width="25" height="29" rx="6" fill="var(--office-chair-pad)" />
    </g>
  )
}

type Pose = StaffStatus

function Mouth({ pose }: { pose: Pose }) {
  if (pose === 'done') return <path d="M45.2 24.2q2.8 2.4 5.6 0" stroke={INK} strokeWidth="1" fill="none" strokeLinecap="round" />
  if (pose === 'error') return <path d="M45.6 25.8q2.4-2 4.8 0" stroke={INK} strokeWidth="1" fill="none" strokeLinecap="round" />
  if (pose === 'blocked') return <circle cx="48" cy="25.2" r="1.1" fill={INK} />
  return <path d="M46.3 24.9h3.4" stroke={INK} strokeWidth="1" strokeLinecap="round" />
}

/**
 * A person sitting down, front view: chair (at a desk or the table), body in the department colour with an initials
 * badge, head, and arms posed by status. Working types, blocked raises a hand, done leans back with the hands behind
 * the head, error and idle sit with the hands on the desk, paused (on the sofa) holds a coffee.
 */
export function Figure({ slug, name, status, colour, setting = 'desk' }: { slug: string; name: string; status: StaffStatus; colour: string; setting?: Setting }) {
  const looks = looksFor(slug)
  const sleeve = shade(colour, -0.16)
  const pose: Pose = status
  const arm = { stroke: sleeve, strokeWidth: 5, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const, fill: 'none' }
  const tag = initials(name)
  // Hands rest lower at the boardroom table, where the room draws the table over them.
  const low = setting === 'table' ? 3.5 : 0

  const handsOnDesk = (
    <g className="office-arms">
      <path d={`M37 35L31.5 44.5L41.5 ${49.5 + low}`} {...arm} />
      <path d={`M59 35L64.5 44.5L54.5 ${49.5 + low}`} {...arm} />
      <circle className="office-hand-l" cx="42" cy={49.6 + low} r="2.5" fill={looks.skin} />
      <circle className="office-hand-r" cx="54" cy={49.6 + low} r="2.5" fill={looks.skin} />
    </g>
  )

  return (
    <svg viewBox="0 0 96 72" className={`office-figure pose-${pose}`} aria-hidden="true" focusable="false">
      <g className="office-lean">
        {setting !== 'sofa' && <Chair />}
        <g className="office-person">
          <path d="M34 60V41.5Q34 31 44.5 31h7Q62 31 62 41.5V60Z" fill={colour} />
          <path d="M38.5 35.5q4.5-3 9.5-3.2" stroke="rgba(255,255,255,0.16)" strokeWidth="1.2" fill="none" strokeLinecap="round" />
          <path d="M44 31.2 48 36.6 52 31.2Z" fill={looks.skin} />
          <path d="M43.4 31 48 37.2 52.6 31" stroke={shade(colour, -0.38)} strokeWidth="1" fill="none" />
          <g>
            <rect x="36.8" y="37.2" width="13.6" height="8.6" rx="1.8" fill="#f4f6f9" />
            <rect x="36.8" y="37.2" width="13.6" height="1.9" rx="0.9" fill={shade(colour, -0.2)} />
            <text x="43.6" y="44.5" textAnchor="middle" fontSize="5.3" fontWeight="700" fill="#1b2029" fontFamily="ui-sans-serif, system-ui, sans-serif">
              {tag}
            </text>
          </g>
          {pose === 'done' && (
            <g className="office-arms">
              <path d="M37.5 34L30.5 23.5L42 15.5" {...arm} />
              <path d="M58.5 34L65.5 23.5L54 15.5" {...arm} />
            </g>
          )}
          <rect x="45" y="26.5" width="6" height="6" rx="2" fill={shade(looks.skin, -0.12)} />
          <circle cx="39.9" cy="21" r="1.6" fill={looks.skin} />
          <circle cx="56.1" cy="21" r="1.6" fill={looks.skin} />
          <circle cx="48" cy="20" r="8.2" fill={looks.skin} />
          <path d="M39.6 20.2a8.4 8.4 0 0 1 16.8 0c-1.2-2.6-4.4-4.2-8.4-4.2s-7.2 1.6-8.4 4.2z" fill={looks.hair} />
          <circle cx="45" cy="21.2" r="1" fill={INK} />
          <circle cx="51" cy="21.2" r="1" fill={INK} />
          <Mouth pose={pose} />
        </g>
      </g>

      {setting === 'desk' && <DeskFurniture status={pose} decor={pose === 'error' ? null : looks.decor} />}

      {setting === 'sofa' ? (
        <g className="office-arms">
          <path d="M37 35L35 46" {...arm} />
          <path d="M59 35L61.5 45L56.5 44" {...arm} />
          <rect x="51.5" y="38.6" width="6.6" height="7.4" rx="1.4" fill="#e9edf2" />
          <path d="M58.1 40.4h1.3a1.8 1.8 0 0 1 0 3.6h-1.3" stroke="#e9edf2" strokeWidth="1.1" fill="none" />
          <circle cx="56" cy="44.4" r="2.3" fill={looks.skin} />
          <path className="office-steam" d="M53.6 36.8q-1.1-1.5 0-3t0-3" stroke="var(--office-steam)" strokeWidth="0.9" fill="none" strokeLinecap="round" />
          <path className="office-steam office-steam-late" d="M56.2 36.8q-1.1-1.5 0-3t0-3" stroke="var(--office-steam)" strokeWidth="0.9" fill="none" strokeLinecap="round" />
        </g>
      ) : pose === 'blocked' ? (
        <>
          <g className="office-arms">
            <path d={`M37 35L31.5 44.5L41.5 ${49.5 + low}`} {...arm} />
            <circle cx="42" cy={49.6 + low} r="2.5" fill={looks.skin} />
          </g>
          <g className="office-raised" style={{ transformOrigin: '59px 34px' }}>
            <path d="M59 34Q66 26 66.5 13.5" {...arm} />
            <circle cx="66.5" cy="11.2" r="2.7" fill={looks.skin} />
          </g>
        </>
      ) : pose === 'done' ? null : (
        handsOnDesk
      )}

      {pose === 'error' && setting === 'desk' && (
        <g>
          <rect x="82" y="46.4" width="5.4" height="1.8" rx="0.9" fill="var(--office-metal)" />
          <rect x="84" y="25" width="1.3" height="22.5" rx="0.6" fill="var(--office-metal)" />
          <path className="office-flag" d="M85.3 25.5h9.2l-2.6 3.6 2.6 3.6h-9.2z" fill="var(--color-attention)" />
        </g>
      )}
    </svg>
  )
}

/** A desk nobody sits at: the paused person's (their things stay on it) or a vacant seat's (bare). At the boardroom
 *  table (or on the sofa) it is just the empty chair: the room draws the table. */
export function EmptyDesk({ slug, setting = 'desk' }: { slug?: string; setting?: Setting }) {
  return (
    <svg viewBox="0 0 96 72" className="office-figure" aria-hidden="true" focusable="false">
      {setting !== 'sofa' && <Chair />}
      {setting === 'desk' && <DeskFurniture status="off" decor={slug ? looksFor(slug).decor : null} />}
    </svg>
  )
}

/** The CEO's desk: wide, with a high-backed chair that stays empty (the CEO is the one looking). */
export function ExecutiveDesk() {
  const glow = `office-lamp-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`
  return (
    <svg viewBox="0 0 132 72" className="office-figure office-figure-wide" aria-hidden="true" focusable="false">
      <defs>
        <radialGradient id={glow} cx="50%" cy="0%" r="70%">
          <stop offset="0%" stopColor="rgba(255,214,150,0.38)" />
          <stop offset="100%" stopColor="rgba(255,214,150,0)" />
        </radialGradient>
      </defs>
      <rect x="49" y="4" width="34" height="46" rx="10" fill="var(--office-exec-chair)" />
      <rect x="52" y="7" width="28" height="38" rx="8" fill="var(--office-exec-chair-pad)" />
      {[60, 66, 72].map((x) => (
        <circle key={x} cx={x} cy="18" r="0.9" fill="rgba(255,255,255,0.18)" />
      ))}
      {[63, 69].map((x) => (
        <circle key={x} cx={x} cy="26" r="0.9" fill="rgba(255,255,255,0.18)" />
      ))}
      <rect x="2" y="46" width="128" height="8" rx="2.5" fill="var(--office-exec-desk-top)" />
      <rect x="2" y="46" width="128" height="1.3" rx="0.65" fill="var(--office-highlight)" />
      <rect x="5" y="53" width="122" height="18" rx="2.5" fill="var(--office-exec-desk-front)" />
      <rect x="5" y="53" width="122" height="1.6" fill="var(--office-shade)" />
      <rect x="9" y="60" width="114" height="0.9" fill="rgba(227,181,104,0.35)" />
      <ellipse cx="20" cy="47" rx="16" ry="6" fill={`url(#${glow})`} />
      <rect x="18.2" y="31" width="1.4" height="15.5" fill="#b9a27a" />
      <path d="M12.5 31.5h12.8l-2.6-6.2h-7.6z" fill="#e3c58f" />
      <rect x="15.5" y="45" width="7.8" height="1.8" rx="0.9" fill="#b9a27a" />
      <path d="M48 46l3.2-12.5h29.6l3.2 12.5z" fill="#9aa3b0" />
      <circle cx="66" cy="39.5" r="1.4" fill="#c9d0da" />
      <rect x="96" y="40" width="5.5" height="6.5" rx="1" fill="#2c333d" />
      <path d="M97.4 40l-1.2-6M99.6 40l0.6-7M100.6 40l2-5.6" stroke="#cfd6df" strokeWidth="0.8" />
      <rect x="106" y="42" width="16" height="4.6" rx="1" fill="#c9a659" />
      <rect x="107.5" y="43.4" width="13" height="1.6" rx="0.6" fill="#8a6f33" />
    </svg>
  )
}

/** A live agent that is not on staff, standing in the lobby with a visitor badge. */
export function VisitorFigure({ id }: { id: string }) {
  const looks = looksFor(`visitor-${id}`)
  return (
    <svg viewBox="0 0 40 56" className="office-visitor-figure" aria-hidden="true" focusable="false">
      <rect x="13.5" y="40" width="5.5" height="14" rx="2.5" fill="var(--office-trousers)" />
      <rect x="21" y="40" width="5.5" height="14" rx="2.5" fill="var(--office-trousers)" />
      <path d="M9 44V28q0-8.5 8.5-8.5h5q8.5 0 8.5 8.5v16z" fill="var(--office-visitor-shirt)" />
      <path d="M15 20l5 9 5-9" stroke="#fbbf24" strokeWidth="1.3" fill="none" />
      <rect x="16" y="28.5" width="8" height="6" rx="1.2" fill="#fde68a" />
      <rect x="17.5" y="30.4" width="5" height="1.1" rx="0.5" fill="#7a5d12" />
      <rect x="17.4" y="15.5" width="5.2" height="5" rx="2" fill={shade(looks.skin, -0.12)} />
      <circle cx="20" cy="11" r="7" fill={looks.skin} />
      <path d="M12.8 11.2a7.2 7.2 0 0 1 14.4 0c-1-2.2-3.8-3.6-7.2-3.6s-6.2 1.4-7.2 3.6z" fill={looks.hair} />
      <circle cx="17.4" cy="12" r="0.9" fill={INK} />
      <circle cx="22.6" cy="12" r="0.9" fill={INK} />
    </svg>
  )
}

export function CoffeeMachine() {
  return (
    <svg viewBox="0 0 44 60" className="office-prop" aria-hidden="true" focusable="false">
      <rect x="6" y="6" width="32" height="50" rx="4" fill="var(--office-machine)" />
      <rect x="6" y="6" width="32" height="11" rx="4" fill="var(--office-machine-top)" />
      <rect x="10" y="9" width="13" height="5" rx="1" fill="#34d399" opacity="0.55" />
      <circle cx="28" cy="11.5" r="1.6" fill="#fbbf24" />
      <circle cx="33" cy="11.5" r="1.6" fill="#94a3b8" />
      <rect x="18" y="20" width="8" height="5" rx="1" fill="var(--office-machine-dark)" />
      <rect x="10" y="27" width="24" height="22" rx="2" fill="var(--office-machine-dark)" />
      <rect x="17" y="38" width="10" height="9" rx="1.6" fill="#e9edf2" />
      <path className="office-steam" d="M20 36q-1.2-1.6 0-3.2t0-3.2" stroke="var(--office-steam)" strokeWidth="1" fill="none" strokeLinecap="round" />
      <path className="office-steam office-steam-late" d="M24 36q-1.2-1.6 0-3.2t0-3.2" stroke="var(--office-steam)" strokeWidth="1" fill="none" strokeLinecap="round" />
      <rect x="8" y="50" width="28" height="3" rx="1.5" fill="var(--office-machine-dark)" />
    </svg>
  )
}

export function Plant({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 40 60" className={className ?? 'office-prop'} aria-hidden="true" focusable="false">
      <ellipse cx="13" cy="24" rx="5" ry="11" transform="rotate(-30 13 24)" fill="#3f8a66" />
      <ellipse cx="27" cy="23" rx="5" ry="11.5" transform="rotate(28 27 23)" fill="#56a67d" />
      <ellipse cx="20" cy="18" rx="4.6" ry="12" fill="#4b9a72" />
      <ellipse cx="9" cy="33" rx="4" ry="8" transform="rotate(-58 9 33)" fill="#5fb187" />
      <ellipse cx="31" cy="33" rx="4" ry="8" transform="rotate(56 31 33)" fill="#468f6b" />
      <path d="M10 38h20l-3 18H13z" fill="#a86f55" />
      <rect x="9" y="37" width="22" height="3.5" rx="1.5" fill="#bd8167" />
    </svg>
  )
}
