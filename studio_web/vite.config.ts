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

// One app: Pausio Studio v3 (studio.html), served by Studio at `/` (alias
// `/studio`) with its hashed bundles under `/assets/`.
export default defineConfig({
  base: '/',
  plugins: [react()],
  build: {
    outDir: '../src/pausio/studio_static/app',
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: {
      input: {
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
      '/favicon.svg': proxyEntry,
    },
  },
});
