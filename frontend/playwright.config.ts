// Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with this program.  If not, see <https://www.gnu.org/licenses/>
//
import { defineConfig, devices } from "@playwright/test";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// Determine the Python executable to use (check for local virtualenv first)
const hasLocalVenv = fs.existsSync(path.join(__dirname, "../.venv/bin/python"));
const pythonExecutable = hasLocalVenv ? ".venv/bin/python" : "python";

const isAiMode = process.env.IQOQO_AI_MODE === "1";

if (process.env.DATABASE_URL && !process.env.DATABASE_URL_TEST) {
  throw new Error(
    "Refusing ambient DATABASE_URL in Playwright E2E harness; set DATABASE_URL_TEST via `make test-e2e` or unset DATABASE_URL."
  );
}

export default defineConfig({
  testDir: "./__tests__/e2e",
  testIgnore: process.env.FEDERATION_PAIR_LIVE
    ? []
    : ["**/federation_pair_live.spec.ts", "**/federation_matrix_workflows.spec.ts"],
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: 1,
  reporter: isAiMode ? [["dot"], ["html", { open: "never" }]] : [["html", { open: "never" }]],
  // Global per-test timeout: 60s
  timeout: 60000,
  use: {
    baseURL: "http://localhost:3002",
    trace: "on-first-retry",
    // Navigation timeout: give pages longer to load (e.g. Next.js JIT compilation)
    navigationTimeout: 60000,
    actionTimeout: process.env.CI ? 15000 : 5000,
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        permissions: ["camera"],
        launchOptions: {
          args: [
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-gpu",
          ],
        },
      },
    },
    {
      name: "firefox",
      use: {
        ...devices["Desktop Firefox"],
      },
    },
    {
      name: "webkit",
      use: {
        ...devices["Desktop Safari"],
      },
    },
  ],
  webServer: process.env.FEDERATION_PAIR_LIVE
    ? undefined
    : [
        {
          command: "IS_E2E=true NODE_OPTIONS='--no-warnings' npm run dev -- -p 3002",
          url: "http://localhost:3002",
          // Never reuse an unrelated dev/preview server during an E2E run.
          reuseExistingServer: !process.env.IS_E2E,
          timeout: 120000,
        },
        {
          // When DATABASE_URL_TEST is set (i.e. running make test-e2e), forward it
          // as DATABASE_URL so Flask connects to the dedicated test database instead
          // of the production/dev one. reuseExistingServer is disabled in this case
          // to ensure the server always starts fresh against the test DB.
          command:
            (process.env.DATABASE_URL_TEST
              ? `DATABASE_URL=${process.env.DATABASE_URL_TEST} `
              : "DATABASE_URL=sqlite:////tmp/e2e_fallback.db ") +
            // E2E_RESET_SECRET gates POST /lending/test/reset (C18 4.1). Playwright
            // spawns this Flask process, so the secret the spec reads from
            // process.env has to be forwarded into it -- otherwise the harness sends
            // a secret the server never sees. Both sides read the same env var.
            `E2E_RESET_SECRET=${process.env.E2E_RESET_SECRET || "e2e-reset-shared-secret"} ` +
            // TESTING is what the /lending/test/reset helper gates on. Nothing set
            // it before, so that call has always returned 403 and the spec discarded
            // the response; it is forwarded here alongside the secret because the two
            // are required together and forwarding one without the other is how the
            // helper stays silently broken. Set only for this spawned process.
            "FEDERATION_ENABLED=true FEDERATION_ALLOW_LOOPBACK=true PYTHONUNBUFFERED=1 RATELIMIT_ENABLED=False TESTING=true " +
            "ADMIN_PASSWORD=${ADMIN_PASSWORD:-E2EBootstrapPassword123!} FLASK_DEBUG=1 FLASK_APP=app PYTHONPATH=. " +
            pythonExecutable +
            " -m flask run --port 5002",
          url: "http://127.0.0.1:5002/api/health",
          reuseExistingServer: !process.env.DATABASE_URL_TEST,
          timeout: 60000,
          cwd: "..",
        },
      ],
});
