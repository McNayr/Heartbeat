/** Colours read from the theme's tokens; effects draw with these and globalAlpha, never their own. */
export interface Paint {
  accent: string
  strong: string
  glow: string
  /** True on a light canvas, for effects that go sparer there. */
  light?: boolean
}

export interface Ripple {
  x: number
  y: number
  /** Scene time at birth, seconds. */
  born: number
  /** 1 for a click, less for activity. */
  strength: number
}

/** What the engine tells an effect each frame. */
export interface Scene {
  w: number
  h: number
  /** Seconds the loop has run (frozen while paused). */
  t: number
  /** Seconds since the last drawn frame; 0 for a still frame. */
  dt: number
  /** null while the pointer is away. */
  pointer: { x: number; y: number } | null
  /** Live ripples only, at most MAX_RIPPLES. */
  ripples: Ripple[]
  /** True while an agent or a task is working. */
  busy?: boolean
}

export interface Effect {
  /** The unmoving part, drawn once per size or theme into an off-screen layer. */
  layout(ctx: CanvasRenderingContext2D, w: number, h: number, paint: Paint): void
  /** The moving part, over that layer. */
  draw(ctx: CanvasRenderingContext2D, scene: Scene, paint: Paint): void
  /** A click (strength 1) or a live-activity pulse, for effects that spawn things. */
  burst?(x: number, y: number, strength: number): void
  /** A job just finished. */
  finish?(): void
}

export type EffectId = 'gridtrail' | 'coderain' | 'lattice' | 'hardlight' | 'cockpit' | 'glyphfall' | 'starfield'
