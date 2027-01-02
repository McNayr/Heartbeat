/**
 * How opaque the background canvas may be. Every pixel it draws is a theme colour over the page's
 * canvas colour, at most at the element's opacity; so the strongest opacity at which the weakest text
 * colour still passes WCAG AA over the effect's solid colour bounds every frame.
 */
type Rgb = [number, number, number]

const MIN_RATIO = 4.6
/** Even where contrast would allow more, it stays a background. */
export const MAX_OPACITY = 0.45
/** Used when a token can't be read. */
export const FALLBACK_OPACITY = 0.1

export function parseHex(value: string): Rgb | null {
  const hex = /^#([0-9a-f]{6})$/i.exec(value.trim())
  if (!hex) return null
  const n = parseInt(hex[1]!, 16)
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
}

function luminance(c: Rgb): number {
  const [r, g, b] = c.map((v) => {
    const s = v / 255
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  }) as Rgb
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

export function contrast(a: Rgb, b: Rgb): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number]
  return (hi + 0.05) / (lo + 0.05)
}

export function safeOpacity(canvas: string, texts: string[], paints: string[]): number {
  const ground = parseHex(canvas)
  const inks = texts.map(parseHex)
  const colours = paints.map(parseHex)
  if (!ground || inks.some((c) => !c) || colours.some((c) => !c)) return FALLBACK_OPACITY
  const passes = (alpha: number) =>
    (colours as Rgb[]).every((paint) => {
      const behind = ground.map((g, i) => paint[i]! * alpha + g * (1 - alpha)) as Rgb
      return (inks as Rgb[]).every((ink) => contrast(ink, behind) >= MIN_RATIO)
    })
  for (let alpha = MAX_OPACITY; alpha > 0; alpha -= 0.005) if (passes(alpha)) return alpha
  return 0
}
