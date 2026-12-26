import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import example from '../examples/mock.json';

export default defineConfig({
  plugins: [react()],
  define: { __MOCK_PLAN__: JSON.stringify(example) },
  server: {
    host: '127.0.0.1',
    proxy: { '/api': 'http://127.0.0.1:' + (process.env.API_PORT || 3000) },
  },
  test: { environment: 'jsdom', include: ['test/**/*.test.tsx'] },
});
