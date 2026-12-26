import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Allow local dev/preview and isolated E2E runs to target a non-default backend
// without editing this file. Production keeps the same-origin default.
const apiTarget = process.env.VITE_API_TARGET || 'http://127.0.0.1:8000';

export default defineConfig({
  plugins: [react()],
  // `ws: true` is required for the authenticated meeting room socket; without
  // it the REST API works while every realtime connection fails in dev/proxy mode.
  server: { port: 5173, proxy: { '/api': { target: apiTarget, ws: true } } },
  preview: { port: 4173, proxy: { '/api': { target: apiTarget, ws: true } } },
});
