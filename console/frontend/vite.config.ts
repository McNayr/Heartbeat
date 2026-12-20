import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vitest/config'

// Dev server binds to loopback only; /api is proxied to the FastAPI backend
// so `npm run dev` works against a live backend, and `VITE_USE_FIXTURES=1`
// makes the client serve src/fixtures/*.json instead of fetching.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: false,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8787', changeOrigin: false },
    },
  },
  preview: { host: '127.0.0.1', port: 4173 },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: false,
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      output: {
        manualChunks(id: string) {
          if (!id.includes('node_modules')) return undefined
          if (/[\\/](@xyflow|d3-[a-z]+)[\\/]/.test(id)) return 'flow'
          if (/[\\/](react-markdown|remark-[a-z-]+|micromark[a-z-]*|mdast-[a-z-]+|unified|unist-[a-z-]+|hast-[a-z-]+|vfile[a-z-]*|property-information|comma-separated-tokens|space-separated-tokens|html-url-attributes|bail|trough|is-plain-obj|devlop|ccount|markdown-table|escape-string-regexp|zwitch|longest-streak|decode-named-character-reference|character-entities[a-z-]*|estree-util-is-identifier-name|trim-lines|style-to-js|style-to-object|inline-style-parser|extend)[\\/]/.test(id)) return 'markdown'
          if (/[\\/](react|react-dom|scheduler|react-router|@tanstack|lucide-react)[\\/]/.test(id)) return 'vendor'
          return undefined
        },
      },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    css: false,
    include: ['src/**/*.test.{ts,tsx}'],
    restoreMocks: true,
  },
})
