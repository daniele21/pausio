import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { fileURLToPath } from 'node:url';

const studioPort = process.env.PAUSIO_STUDIO_PORT || '8765';
const studioOrigin = `http://127.0.0.1:${studioPort}`;

const proxyEntry = {
  target: studioOrigin,
  changeOrigin: true,
  headers: {
    Origin: studioOrigin,
  },
};

export default defineConfig({
  base: '/workflow/',
  plugins: [react()],
  build: {
    outDir: '../src/pausio/studio_static/workflow',
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: {
      // index.html = legacy workflow v2 (/workflow), studio.html = v3 (/studio).
      input: {
        workflow: fileURLToPath(new URL('./index.html', import.meta.url)),
        studio: fileURLToPath(new URL('./studio.html', import.meta.url)),
      },
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': proxyEntry,
      '/library': proxyEntry,
      '/favicon.svg': proxyEntry,
    },
  },
});
