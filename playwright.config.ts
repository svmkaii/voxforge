import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests/browser',
  outputDir: '.local/browser-results',
  workers: 1,
  reporter: 'list',
  use: {
    baseURL: 'http://127.0.0.1:8766',
    viewport: { width: 1440, height: 1000 },
    launchOptions: { executablePath: process.env.VOXFORGE_CHROMIUM || undefined },
  },
  webServer: {
    command: process.platform === 'win32' ? '.venv\\Scripts\\python.exe tests/web_server.py' : '.venv/bin/python tests/web_server.py',
    url: 'http://127.0.0.1:8766', reuseExistingServer: false, timeout: 15000,
  },
});
