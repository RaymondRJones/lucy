import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

const apiUrl = process.env.NEXT_PUBLIC_API_BASE_URL;
const webUrl = process.env.LUCY_TEST_WEB_URL;
if (!apiUrl || !webUrl || !process.env.GREEN_CARD_PACKET_DATABASE_URL) {
  // Without these, the API would open the real case data in storage/.
  throw new Error("Run the browser tests with `npm run test:web` from the repository root.");
}

export default defineConfig({
  testDir: "./e2e",
  // All tests share one local database, as the app does.
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: process.env.CI ? [["github"], ["list"], ["html", { open: "never" }]] : [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: webUrl,
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: `node scripts/python.mjs -m uvicorn app.main:app --app-dir apps/api --port ${new URL(apiUrl).port}`,
      cwd: path.resolve(__dirname, "../.."),
      url: `${apiUrl}/health`,
    },
    {
      // A production build, so no page waits on the dev server to compile.
      command: `npm run build && npm run start -- --hostname localhost --port ${new URL(webUrl).port}`,
      url: webUrl,
      env: { NEXT_DIST_DIR: ".next-test" },
      timeout: 240_000,
    },
  ],
});
