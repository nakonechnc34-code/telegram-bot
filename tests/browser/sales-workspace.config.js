const { defineConfig } = require('@playwright/test');
module.exports = defineConfig({
  testDir: '.', testMatch: 'sales-workspace.spec.js',
  use: { browserName: 'chromium', baseURL: 'https://localhost:8891', ignoreHTTPSErrors: true },
  webServer: { command: 'python sales_workspace_server.py', url: 'https://localhost:8891/',
    ignoreHTTPSErrors: true, timeout: 20000, reuseExistingServer: false },
});
