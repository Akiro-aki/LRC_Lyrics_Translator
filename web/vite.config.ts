import { svelte } from '@sveltejs/vite-plugin-svelte'
import { defineConfig } from 'vite'

// `pnpm build` writes into the Python package, which serves the UI.
// `pnpm dev` proxies /api to a running `audio2lrc-server --port 8765`
// (start it with A2LRC_TOKEN=dev and run Vite with VITE_A2LRC_TOKEN=dev).
export default defineConfig({
  plugins: [svelte()],
  build: {
    outDir: '../src/audio2lrc/server/static',
    emptyOutDir: true,
    assetsInlineLimit: 0,
  },
  server: {
    proxy: { '/api': { target: 'http://127.0.0.1:8765', headers: { host: '127.0.0.1:8765' } } },
  },
})
