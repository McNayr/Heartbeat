import { expect, it } from 'vitest'

// Guards the jsdom shims in setup.ts that @xyflow/react (d3-zoom/d3-drag)
// depends on; if they regress, the Map tests fail with opaque d3 errors.
it('jsdom shims: UIEvent.view defaults to window, ResizeObserver and DOMMatrixReadOnly exist', () => {
  const ev = new MouseEvent('mousedown', { bubbles: true })
  expect(ev.view).toBe(window)
  expect(typeof ResizeObserver).toBe('function')
  expect(typeof DOMMatrixReadOnly).toBe('function')
  expect(new DOMMatrixReadOnly('translate(0px, 0px) scale(1.5)').m22).toBe(1.5)
  const el = document.createElement('div')
  el.style.width = '640px'
  expect(el.offsetWidth).toBe(640)
})
