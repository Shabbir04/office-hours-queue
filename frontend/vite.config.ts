import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // `npm run dev` sends API calls and the live queue to uvicorn on port 8000. Start
    // uvicorn with APP_URL=http://localhost:5173, so it accepts changes from this page.
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', ws: true },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    restoreMocks: true,
    // e2e/ holds Playwright tests, which run against the real app (npm run e2e).
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
