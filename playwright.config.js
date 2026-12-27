const { defineConfig, devices } = require("@playwright/test");
module.exports = defineConfig({
  testDir: "./tests", testMatch: "browser.spec.js", workers: 1,
  timeout: 60000, retries: 0, reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:18765", trace: "retain-on-failure",
    screenshot: "only-on-failure", colorScheme: "light",
    launchOptions: process.env.KO_CHROMIUM_PATH ? { executablePath: process.env.KO_CHROMIUM_PATH } : {},
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 1000 } } },
    { name: "android-phone", use: { ...devices["Pixel 7"], defaultBrowserType: "chromium" } },
  ],
  webServer: {
    command: `${process.env.KO_PYTHON || "python"} scripts/run_browser_server.py`,
    url: "http://127.0.0.1:18765/api/system/health", reuseExistingServer: false,
    timeout: 30000,
  },
});
