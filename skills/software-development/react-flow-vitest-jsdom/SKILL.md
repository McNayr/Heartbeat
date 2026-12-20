---
name: react-flow-vitest-jsdom
description: Use when testing @xyflow/react in vitest+jsdom. Shim DOM.
---

# @xyflow/react under vitest + jsdom

React Flow renders nothing (or throws from d3) in jsdom unless the browser
APIs it measures with exist. Put these in the vitest `setupFiles`.

## Shims (setup.ts)

```ts
class ResizeObserverShim { constructor(private cb: ResizeObserverCallback) {} observe(t: Element) { this.cb([{ target: t } as ResizeObserverEntry], this as any) } unobserve() {} disconnect() {} }
class DOMMatrixReadOnlyShim { m22: number; constructor(t?: string) { const s = t?.match(/scale\(([1-9.]+)\)/)?.[1]; this.m22 = s ? +s : 1 } }
globalThis.ResizeObserver ??= ResizeObserverShim as any
globalThis.DOMMatrixReadOnly ??= DOMMatrixReadOnlyShim as any
Object.defineProperties(HTMLElement.prototype, {
  offsetHeight: { configurable: true, get() { return parseFloat(this.style.height) || 600 } },
  offsetWidth: { configurable: true, get() { return parseFloat(this.style.width) || 1000 } },
})
;(SVGElement.prototype as any).getBBox = () => ({ x: 0, y: 0, width: 0, height: 0 })
// user-event builds MouseEvents with view: undefined as an OWN property, so a
// prototype getter alone is not enough for d3-zoom (`event.view.document`).
const desc = Object.getOwnPropertyDescriptor(UIEvent.prototype, 'view')
Object.defineProperty(UIEvent.prototype, 'view', { configurable: true, get() { return desc?.get?.call(this) ?? window } })
```

## Rules

- Give custom node root elements the `nopan` class and set `nodesDraggable={false}`
  when nodes are click targets: a mousedown on a pannable node reaches d3-zoom,
  which crashes in jsdom (`Cannot read properties of null (reading 'document')`)
  even with the shim, because user-event overrides `view` per instance.
- Set explicit `width`/`height` on each node object so edges can compute
  positions before measurement (`node.measured ?? node.width`).
- Keep `nodeTypes`/`edgeTypes` as module-level constants (HMR warning #002 otherwise).
- Query nodes via your own `data-testid`, not `.react-flow__node`, and use
  `findAllBy*` — nodes appear after the first measure tick.
- Do not pass `proOptions={{ hideAttribution: true }}` without a Pro licence;
  style `.react-flow__attribution` to be subtle instead.
- Deterministic layouts: run `d3-force` synchronously (`sim.stop(); sim.tick(n)`)
  with seeded positions; d3-force's default LCG makes results reproducible.
