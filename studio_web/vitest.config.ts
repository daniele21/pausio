// Vitest config for the Studio v3 component/behaviour tests. Kept separate
// from vite.config.ts so the two-entry production build stays untouched.
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    include: ['src/studio/**/*.test.{ts,tsx}'],
    setupFiles: ['src/studio/test/setup.ts'],
    css: false,
    restoreMocks: true,
    testTimeout: 15000,
  },
});
