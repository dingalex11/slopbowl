// @ts-check
const { defineConfig } = require('@playwright/test');

const python = process.env.PYTHON || (process.platform === 'win32'
  ? '.venv\\Scripts\\python.exe'
  : '.venv/bin/python');

module.exports = defineConfig({
  testDir: './tests/e2e',
  timeout: 45_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: 'http://127.0.0.1:8099',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    // The AI station records the answer locally. A fake device lets the browser
    // tests exercise Submit answer without asking for real microphone hardware.
    permissions: ['microphone'],
    launchOptions: {
      args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'],
    },
  },
  webServer: {
    command: `"${python}" dev_server.py`,
    url: 'http://127.0.0.1:8099/healthz',
    reuseExistingServer: true,
    timeout: 30_000,
    env: { PORT: '8099', APP_ENV: 'development' },
  },
});
