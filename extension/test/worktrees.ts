// Choosing a worktree, from those wormhole knows.

import fs from "node:fs";
import http from "node:http";
import { EXTENSION_ID, testHost } from "./host.ts";
import { check, finish, launch } from "./launch.ts";

const URL = "https://example.com/about";
// The last visited first, as wormhole has them.
const WORKTREES = [
  { project_key: "delta:foo", working_tree: "/w/delta/foo/delta", visited_at: 3 },
  { project_key: "other-delta", working_tree: "/w/other-delta", visited_at: 2 },
  { project_key: "delta", working_tree: "/src/delta", visited_at: 1 },
];

const wormhole = http.createServer((_, response) => response.end(JSON.stringify(WORKTREES)));
await new Promise<void>((resolve) => wormhole.listen(0, "127.0.0.1", resolve));
const address = wormhole.address();
const { tmp, profile } = testHost(typeof address === "object" && address ? address.port : 1);
const context = await launch(profile);
try {
  const page = await context.newPage();
  await page.route(URL, (route) => route.fulfill({ contentType: "text/html", body: "<p>x</p>" }));
  await page.goto(URL);
  const [worker] = context.serviceWorkers();
  const tabId = await worker?.evaluate(
    async (url) => (await chrome.tabs.query({ url }))[0]?.id,
    URL,
  );
  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${EXTENSION_ID}/panel.html?tab=${tabId}`);
  check(
    !(await panel.isVisible("#compose .target")),
    "with no session for the page, nothing is said of one under the box",
  );
  await panel.click("#compose textarea");
  await panel.keyboard.type("Hi");
  await panel.keyboard.press("Enter");
  await panel.waitForSelector('#chooser .row:has-text("other-delta")', { timeout: 10000 });
  const titles = () =>
    panel.$$eval("#chooser .row .title", (rows) => rows.map((r) => r.textContent));
  check(
    JSON.stringify((await titles()).slice(0, 3)) ===
      JSON.stringify(["delta:foo", "other-delta", "delta"]),
    `with nothing typed, the last visited are first: ${await titles()}`,
  );
  await panel.keyboard.type("delta");
  check(
    JSON.stringify(await titles()) === JSON.stringify(["delta", "delta:foo", "other-delta"]),
    `what is typed exactly is first, then what starts with it: ${await titles()}`,
  );
} finally {
  await context.close();
  wormhole.close();
  fs.rmSync(tmp, { recursive: true, force: true });
}
finish();
