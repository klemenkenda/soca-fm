import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// `npm run dev` passes /api on to an API. By default the one started on this machine with
// `python -m soca_fm.api`; SOCA_DT_API names another (never write a real host into this file).
const api = process.env.SOCA_DT_API ?? 'http://127.0.0.1:8001';

export default defineConfig({
  // The address the built application is served under; "/" until the old site is gone.
  base: process.env.SOCA_DT_BASE ?? '/',
  plugins: [react()],
  server: {
    proxy: { '/api': { target: api, changeOrigin: true } },
  },
  build: { outDir: 'dist', sourcemap: true },
  test: {
    environment: 'jsdom',
    globals: true,
    testTimeout: 30_000,
    setupFiles: ['src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'], // e2e/ is Playwright's
    css: { modules: { classNameStrategy: 'non-scoped' } },
  },
});
