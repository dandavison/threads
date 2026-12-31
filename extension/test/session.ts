// Choosing the session a comment goes to, where no agent is listening and none was used before.

import fs from "node:fs";
import { EXTENSION_ID, testHost } from "./host.ts";
import { check, finish, launch } from "./launch.ts";

const URL = "https://example.com/new-page";
const PAGE = `<!doctype html><html><head><title>A page</title></head><body>
<p id="first">Durable execution is overrated.</p>
<p id="second">Agents need it.</p>
</body></html>`;

const { tmp, profile, threads, reply } = testHost();
const context = await launch(profile);
try {
  const page = await context.newPage();
  await page.route(URL, (route) => route.fulfill({ contentType: "text/html", body: PAGE }));
  await page.goto(URL);
  const [worker] = context.serviceWorkers();
  const tabId = await worker?.evaluate(
    async (url) => (await chrome.tabs.query({ url }))[0]?.id,
    URL,
  );
  await worker?.evaluate(() => {
    chrome.sidePanel.open = async () => {};
  });
  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${EXTENSION_ID}/panel.html?tab=${tabId}`);
  await panel.waitForFunction(() => document.getElementById("empty")?.title.includes("Alt-click"));

  await page.bringToFront();
  await page.click("#first", { modifiers: ["Alt"] });
  await panel.click('.card textarea[placeholder="Comment"]');
  await panel.keyboard.type("Overrated by whom?");
  await panel.keyboard.press("Enter");
  const opened = await panel
    .waitForSelector("#chooser .row", { timeout: 10000 })
    .then(() => true)
    .catch(() => false);
  check(opened, "a comment sent with no session asks for one");
  check(
    JSON.parse(threads(["show", URL, "--json"])).threads.length === 0,
    "it is not sent until one is chosen",
  );
  await panel.keyboard.press("Escape");
  check(
    (await panel.inputValue('.card textarea[placeholder="Comment"]')) === "Overrated by whom?",
    "with none chosen, the comment is still in its box",
  );
  await panel.keyboard.press("Enter");
  await panel.waitForSelector("#chooser .row");
  await panel.keyboard.press("Enter");
  await panel.keyboard.type("parser");
  await panel.keyboard.press("Enter");
  const first = '.card:has-text("Overrated by whom?")';
  await panel.waitForSelector(`${first} strong:text("fine")`, { timeout: 15000 });
  check(
    (await panel.textContent(`${first} .target`)) === "Fix the parser · /work/parser",
    "once one is chosen, the comment is sent to it",
  );

  // A comment that waits, as its agent stopped listening before it took it.
  const waiting = JSON.parse(threads(["show", URL, "--json"])).threads[0].id;
  reply(waiting, "Anyone there?");
  const line = `${first} .target`;
  await panel.waitForFunction(
    (selector) => {
      const card = document.querySelector(".card");
      const target = document.querySelector<HTMLButtonElement>(`.card ${selector}`);
      return card?.textContent?.includes("Anyone there?") && target && !target.disabled;
    },
    ".target",
    { timeout: 10000 },
  );
  check(
    (await panel.$(`${first}.pulsing`)) === null,
    "a comment that waits with no agent listening doesn't pulse, as nothing is being done",
  );
  await panel.click(line);
  await panel.waitForSelector("#chooser .row");
  await panel.keyboard.press("Enter");
  await panel.keyboard.type("bot new");
  await panel.keyboard.press("Enter");
  await panel.waitForFunction(
    () => document.querySelector(".card")?.textContent?.match(/It is fine/g)?.length === 2,
    undefined,
    { timeout: 15000 },
  );
  const log = fs.readFileSync(`${tmp}/agent-log`, "utf8");
  check(
    log.split("Anyone there?").length === 2,
    "it is sent, once, to the session chosen for it on its line",
  );
} finally {
  await context.close();
  fs.rmSync(tmp, { recursive: true, force: true });
}
finish();
