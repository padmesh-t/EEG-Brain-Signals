import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/auth': 'http://localhost:8000',
      '/api': 'http://localhost:8000',
      '/data': 'http://localhost:8000',
      '/latest': 'http://localhost:8000',
      '/set_label': 'http://localhost:8000',
      '/status': 'http://localhost:8000',
      '/train': 'http://localhost:8000',
      '/health': 'http://localhost:8000',
      '/assistant': 'http://localhost:8000',
    },
  },
});
