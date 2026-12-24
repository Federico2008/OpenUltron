import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// Ultron builds this page by itself and serves it from its own server (desktop_hud.py).
// `npm run dev` is only for changing the page: ULTRON_API is the address of a running Ultron.
const api = process.env.ULTRON_API || 'http://127.0.0.1:8000';

export default defineConfig({
  plugins: [react()],
  build: { target: ['edge111', 'chrome111', 'firefox121', 'safari16.4'] },
  server: { port: 5173, proxy: { '/v1': api, '/health': api } },
});
