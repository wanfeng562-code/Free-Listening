import { defineConfig, devices } from '@playwright/test';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
process.env.FREELISTEN_E2E_TOKEN ||= randomUUID();
const python = path.resolve(import.meta.dirname, process.platform === 'win32' ? '../.venv/Scripts/python.exe' : '../.venv/bin/python');
export default defineConfig({
  testDir: './e2e', fullyParallel: false, workers: 1,
  globalTeardown: './e2e/teardown.ts',
  use: { baseURL: 'http://127.0.0.1:18765', trace: 'retain-on-failure', channel: process.platform === 'win32' ? 'chrome' : undefined },
  projects: [{ name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 960 } } }],
  webServer: { command: `"${python}" ../scripts/e2e_server.py`, url: 'http://127.0.0.1:18765/api/v1/health', reuseExistingServer: false, timeout: 30000 },
});
