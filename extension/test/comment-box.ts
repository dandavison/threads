// Alt-click or Alt-i on a web page starts a thread in the side panel, with a box there for its
// first comment. Chrome gives the panel no way to take the keyboard from the page, so the person
// clicks the box to write in it.

import { EXTENSION_ID } from "./host.ts";
import { check, finish, launch } from "./launch.ts";

const URL = "https://example.com/article";
const PAGE = `<!doctype html><html><head><title>An article</title></head><body>
<h1>An article</h1>
<p id="first">Durable execution is overrated.</p>
<p id="second">Agents need durable execution more than anything.</p>
<input id="search" placeholder="Search">
</body></html>`;

const context = await launch();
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
  await page.bringToFront();

  const box = '.card textarea[placeholder="Comment"]';
  const draft = async () => {
    await panel.waitForSelector(box, { timeout: 5000 }).catch(() => null);
    return panel.isVisible(box);
  };

  await page.click("#second", { modifiers: ["Alt"] });
  check(await draft(), "alt-click starts a thread in the panel, with a box for its first comment");
  check((await page.$("textarea")) === null, "no comment box opens on the page");
  check(
    (await panel.textContent(".card .quote"))?.includes("Agents need durable execution") === true,
    "the thread's card shows the part of the page it is on",
  );
  check(
    ((await panel.getAttribute(box, "title")) ?? "").includes("Enter"),
    "the box says how to send in a tooltip",
  );
  await panel.click(box);
  await panel.keyboard.type("Really?");
  check((await panel.inputValue(box)) === "Really?", "typing in the box writes the comment");
  await panel.keyboard.press("Escape");
  check(!(await panel.isVisible(box)), "Esc cancels the thread");

  // Select some words, then move the pointer away: Alt-i comments on the selection.
  await page.bringToFront();
  await page.evaluate(() => {
    const text = document.querySelector("#first")?.firstChild as Text;
    const range = document.createRange();
    range.setStart(text, 0);
    range.setEnd(text, 7);
    getSelection()?.removeAllRanges();
    getSelection()?.addRange(range);
  });
  await page.mouse.move(5, 700);
  await page.keyboard.press("Alt+KeyI");
  check(
    (await draft()) && (await panel.textContent(".card .quote"))?.trim() === "Durable",
    "Alt-i starts a thread on the selection",
  );
  await panel.click(box);
  await panel.keyboard.press("Escape");

  // Alt-i with the pointer over a part, and nothing selected.
  await page.bringToFront();
  await page.evaluate(() => getSelection()?.removeAllRanges());
  await page.hover("#second");
  await page.keyboard.press("Alt+KeyI");
  check(await draft(), "Alt-i starts a thread on the part under the pointer");
} finally {
  await context.close();
}
finish();
