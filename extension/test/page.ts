// A comment on the whole page, written in the box at the bottom of the panel.

import fs from "node:fs";
import { EXTENSION_ID, testHost } from "./host.ts";
import { check, finish, launch } from "./launch.ts";

const URL = "https://example.com/about";
const PAGE = `<!doctype html><html><head><title>About us</title></head><body>
<p id="first">We make tools.</p>
</body></html>`;

const { tmp, profile, threads } = testHost();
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
  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${EXTENSION_ID}/panel.html?tab=${tabId}`);

  const box = "#compose textarea";
  const ready = await panel
    .waitForFunction(
      (selector) => document.activeElement === document.querySelector(selector),
      box,
      { timeout: 10000 },
    )
    .then(() => true)
    .catch(() => false);
  check(ready, "the panel opens with an empty box at the bottom, ready to type in");
  if (!ready) throw new Error("no box");
  const at = await panel.$eval(box, (el) => {
    const { bottom } = el.getBoundingClientRect();
    return { bottom, height: innerHeight, words: (el as HTMLTextAreaElement).placeholder };
  });
  check(
    at.height - at.bottom < 40 && at.words === "",
    `it is at the bottom, with no words in it (${JSON.stringify(at)})`,
  );

  await panel.keyboard.type("What is this page about?");
  await panel.keyboard.press("Enter");
  await panel.waitForSelector("#chooser .row", { timeout: 10000 });
  await panel.keyboard.press("Enter");
  await panel.keyboard.type("bot new");
  await panel.keyboard.press("Enter");
  const thread = '#bottom .card:has-text("What is this page about?")';
  await panel.waitForSelector(`${thread} strong:text("fine")`, { timeout: 15000 });
  check(true, "the comment and the agent's reply are a thread above the box");
  check(
    (await panel.inputValue(box)) === "" && (await panel.$(`${thread} .quote`)) === null,
    "the box is empty again, and the thread quotes nothing",
  );
  const [stored] = JSON.parse(threads(["show", URL, "--json"])).threads;
  check(stored?.anchor?.page === true, "it is stored as a comment on the whole page");
  const log = fs.readFileSync(`${tmp}/agent-log`, "utf8");
  check(
    log.includes(JSON.stringify(`Comment on ${URL}\n\nWhat is this page about?`)),
    "the agent is told the page and the comment",
  );

  // Another comment on the page goes to the session made for the first.
  await panel.click(box);
  await panel.keyboard.type("And who wrote it?");
  await panel.keyboard.press("Enter");
  const second = '#bottom .card:has-text("And who wrote it?")';
  await panel.waitForSelector(`${second} strong:text("fine")`, { timeout: 15000 });
  const sent = fs
    .readFileSync(`${tmp}/agent-log`, "utf8")
    .trim()
    .split("\n")
    .map((line) => JSON.parse(line));
  check(
    sent.length === 2 && sent[1].session === "made",
    `a later comment on the page goes to the session made for the first: ${JSON.stringify(sent.map((s) => s.session))}`,
  );
} finally {
  await context.close();
  fs.rmSync(tmp, { recursive: true, force: true });
}
finish();
