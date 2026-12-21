// Launches Playwright's bundled Chromium headlessly with the built extension loaded, as the owner's
// chrome-etc extension's tests do. Branded Chrome (channel "chrome") ignores --load-extension.

import path from "node:path";
import { type BrowserContext, chromium } from "playwright";

export const EXTENSION = path.join(import.meta.dirname, "..");

export async function launch(userDataDir = ""): Promise<BrowserContext> {
  const context = await chromium.launchPersistentContext(userDataDir, {
    channel: "chromium",
    headless: true,
    args: [`--disable-extensions-except=${EXTENSION}`, `--load-extension=${EXTENSION}`],
    viewport: { width: 1200, height: 800 },
  });
  // Content scripts are registered once the service worker is running.
  if (context.serviceWorkers().length === 0) {
    await context.waitForEvent("serviceworker", { timeout: 10000 });
  }
  return context;
}

const failures: string[] = [];

export function check(ok: boolean, description: string): void {
  console.log(`${ok ? "PASS" : "FAIL"}  ${description}`);
  if (!ok) failures.push(description);
}

/** Exit non-zero if a check failed. */
export function finish(): void {
  if (failures.length > 0) {
    console.log(`\n${failures.length} failed`);
    process.exit(1);
  }
}
