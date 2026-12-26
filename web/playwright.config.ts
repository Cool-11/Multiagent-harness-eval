import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: 'e2e',
  workers: 1,
  use: {
    baseURL: 'http://127.0.0.1:4175',
    launchOptions: { executablePath: process.env.CHROMIUM_PATH },
  },
  webServer: {
    command: 'npm run dev -- --port 4175 --strictPort',
    env: { API_PORT: '3015' },
    url: 'http://127.0.0.1:4175',
  },
});
