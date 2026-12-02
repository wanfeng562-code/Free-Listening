import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import fs from 'node:fs';
import path from 'node:path';

const runtimePath = path.resolve(import.meta.dirname, '../.runtime/bootstrap.json');
let runtime = { url: 'http://127.0.0.1:8765', token: '' };
if (fs.existsSync(runtimePath)) runtime = JSON.parse(fs.readFileSync(runtimePath, 'utf8'));

export default defineConfig({
  plugins: [react()], clearScreen: false,
  server: {
    port: 1420, strictPort: true,
    proxy: { '/api': {
      target: runtime.url,
      headers: runtime.token ? { Authorization: `Bearer ${runtime.token}` } : {},
      configure(proxy) {
        // Session URLs must stay behind the development proxy in browser mode.
        proxy.on('proxyRes', response => { delete response.headers['content-security-policy']; });
      },
    } },
  },
  build: { target: 'es2022', outDir: 'dist' },
});
