const { defineConfig, devices } = require('@playwright/test');
module.exports = defineConfig({
  testDir: './tests/browser',
  timeout: 30000,
  retries: process.env.CI ? 1 : 0,
  reporter: 'list',
  use: {baseURL: process.env.DASHBOARD_URL || 'http://127.0.0.1:8765', screenshot:'only-on-failure'},
  projects: [
    {name:'desktop', use:{...devices['Desktop Chrome'], viewport:{width:1440,height:1050}}},
    {name:'mobile', use:{...devices['iPhone 13'], defaultBrowserType:'chromium'}},
  ],
  webServer: process.env.DASHBOARD_URL ? undefined : {command:'python3 -m http.server 8765 --bind 127.0.0.1', url:'http://127.0.0.1:8765',reuseExistingServer:!process.env.CI},
});
