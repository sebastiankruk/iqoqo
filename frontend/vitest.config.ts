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
import path from "path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

/**
 * Vitest configuration for the iqoqo frontend.
 *
 * Uses happy-dom as the DOM environment (fully ESM-compatible, lighter than
 * jsdom). Path alias "@/" mirrors the tsconfig.json paths so that the same
 * import style used in source files works inside test files too.
 */
const isAiMode = Boolean(process.env.IQOQO_AI_MODE);

export default defineConfig({
  plugins: [react()],

  test: {
    environment: "happy-dom",

    ...(isAiMode ? { reporter: "dot", onConsoleLog: () => false } : {}),

    // Inject vi, describe, it, expect etc. as globals (no need to import them).
    globals: true,

    // Run the shared setup before every test file.
    setupFiles: ["./vitest.setup.ts"],

    // Pick up all unit/component test files; exclude e2e/ which is run by Playwright.
    include: ["__tests__/**/*.test.{ts,tsx}", "tests/**/*.test.{ts,tsx}"],
    exclude: ["__tests__/e2e/**", "tests/e2e/**"],

    coverage: {
      provider: "v8",
      reporter: ["text", "json-summary", "html"],
      include: ["components/**/*.{ts,tsx}", "lib/**/*.{ts,tsx}", "app/**/*.{ts,tsx}"],
      exclude: ["**/*.d.ts", "**/*.stories.*", "node_modules/**"],
    },
  },

  resolve: {
    alias: {
      // Resolve the "@/" root alias used throughout the codebase.
      "@": path.resolve(import.meta.dirname, "."),
    },
  },
});
