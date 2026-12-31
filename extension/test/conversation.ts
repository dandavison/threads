// A conversation with an agent about a web page, end to end: the page, the side panel, the native
// host (`threads native-host`, from this checkout) and `threads listen` / `threads reply`.

import fs from "node:fs";
import { EXTENSION_ID, testHost } from "./host.ts";
import { check, finish, launch } from "./launch.ts";

const URL = "https://example.com/article";
const PAGE = `<!doctype html><html><head><title>An article</title></head><body>
<h1>An article</h1>
<p id="first">Durable execution is overrated.</p>
<p id="second">Agents need durable execution more than anything.</p>
<figure><img id="table" src="https://example.com/table.png" alt="A table" width="100" height="100"></figure>
</body></html>`;
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);

const { tmp, profile, threads, spawnThreads } = testHost();

const context = await launch(profile);
try {
  const page = await context.newPage();
  await page.route(URL, (route) => route.fulfill({ contentType: "text/html", body: PAGE }));
  await context.route("https://example.com/table.png", (route) =>
    route.fulfill({ contentType: "image/png", body: PNG }),
  );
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
  check(
    !(await panel.textContent("#empty"))?.includes("Alt-click"),
    "the panel says how to comment in a tooltip, not in its text",
  );

  // Listening icon shows when `threads listen` is active.
  const listening = () => panel.getAttribute("#listening", "data-tip");
  await panel.waitForFunction(
    () => document.getElementById("listening")?.dataset.tip?.startsWith("No agent is listening"),
    undefined,
    { timeout: 15000 },
  );
  check(true, "the listening icon says no agent is listening");
  await panel.bringToFront();
  await panel.hover("#listening");
  const tip = () =>
    panel.evaluate(() => {
      const el = document.querySelector<HTMLElement>("#tip:not([hidden])");
      const box = el?.getBoundingClientRect();
      const fits = box && box.left >= 0 && box.right <= innerWidth && box.width > 0;
      return fits ? el?.textContent : null;
    });
  check(
    (await tip()) === "No agent is listening",
    "an icon's tooltip is there as soon as the pointer is on it, within the panel",
  );
  const listener = spawnThreads(["listen", URL, "--agent", "watcher"], "abc");
  await panel
    .waitForFunction(
      () => document.getElementById("listening")?.dataset.tip?.includes("watcher is listening"),
      undefined,
      { timeout: 15000 },
    )
    .catch(() => {});
  check(
    (await listening())?.includes("watcher is listening") === true &&
      (await panel.$("#listening.on")) !== null,
    `the listening icon says which agent is listening: ${await listening()}`,
  );
  const titled = await panel
    .waitForFunction(
      () => document.getElementById("listening")?.dataset.tip?.includes("Fix the parser"),
      undefined,
      { timeout: 8000 },
    )
    .catch(() => null);
  check(titled !== null, `it says what the agent's session is called: ${await listening()}`);
  check(
    (await tip())?.includes("Fix the parser") === true,
    "a tooltip that is showing changes with what it says",
  );
  await panel.mouse.move(100, 500);
  check((await tip()) === null, "it goes when the pointer does");
  listener.kill();
  await new Promise((resolve) => listener.once("exit", resolve));

  /** Comment on a part of the page while an agent listens, giving what the agent is told. */
  const comment = async (part: string, body: string): Promise<string> => {
    const agent = spawnThreads(["listen", page.url(), "--agent", "bot"]);
    let told = "";
    agent.stdout?.on("data", (data) => {
      told += data;
    });
    const exited = new Promise((resolve) => agent.once("exit", resolve));
    await panel.waitForFunction(
      () => document.getElementById("listening")?.dataset.tip?.includes("bot is listening"),
      undefined,
      { timeout: 15000 },
    );
    await page.bringToFront();
    await page.click(part, { modifiers: ["Alt"] });
    await panel.click('.card textarea[placeholder="Comment"]');
    await panel.keyboard.type(body);
    await panel.keyboard.press("Enter");
    await exited;
    return told;
  };
  const listened = await comment("#second", "Why is it **durable**?");

  const card = ".card";
  await panel.waitForSelector(`${card} strong`, { timeout: 15000 });
  check(
    (await panel.textContent(`${card} .body`))?.includes("Why is it durable?") === true,
    "the comment written on the page is a thread in the panel, its Markdown rendered",
  );
  check(
    (await panel.$(`${card}.pulsing`)) !== null &&
      !(await panel.isVisible(`${card} textarea`)) &&
      !(await panel.textContent(card))?.includes("Waiting"),
    "while the comment is with an agent, the card pulses with no reply box, and says nothing",
  );
  const [shown] = JSON.parse(threads(["show", URL, "--json"])).threads;
  check(shown?.pageUrl === URL, "the thread is stored for the page URL");

  await page.waitForFunction(() => (CSS.highlights.get("threads-active")?.size ?? 0) > 0);
  const cardTop = await panel.$eval(card, (e) => e.getBoundingClientRect().top);
  const partTop = await page.$eval("#second", (e) => e.getBoundingClientRect().top);
  check(Math.abs(cardTop - partTop) < 40, `the card is beside its part (${cardTop}, ${partTop})`);

  // The agent replies.
  check(
    listened.includes(`New comment on thread ${shown.id}`),
    "threads listen receives the comment",
  );
  await panel.waitForSelector(`${card}.pulsing`, { timeout: 15000 });
  check(true, "the card pulses while an agent works on the comment");
  threads(["reply", shown.id, "--agent", "bot"], "It **persists** its progress.");
  await panel.waitForFunction(
    () => document.querySelector(".card")?.textContent?.includes("persists its progress"),
    undefined,
    { timeout: 15000 },
  );
  check(
    (await panel.$(`${card}.pulsing`)) === null && (await panel.$(`${card} strong`)) !== null,
    "the agent's reply is shown, and the card stops pulsing",
  );
  check(
    await panel.isVisible(`${card} textarea`),
    "once the agent has replied, the card has a reply box",
  );

  // A reply longer than the card has room for scrolls within it, under the box.
  const long = Array.from({ length: 80 }, (_, i) => `Line ${i} of a long answer.`).join("\n\n");
  threads(["reply", shown.id, "--agent", "bot"], long);
  await panel.waitForFunction(
    () => document.querySelector(".card")?.textContent?.includes("Line 79"),
    undefined,
    { timeout: 15000 },
  );
  const inView = await panel.$eval(".card", (el) => {
    const box = el.querySelector("textarea")?.getBoundingClientRect();
    const card = el.getBoundingClientRect();
    return box !== undefined && box.height > 0 && box.bottom <= card.bottom && box.top >= card.top;
  });
  check(inView, "the reply box of a card too long for the panel is in view at its bottom");

  await page.reload();
  await panel.waitForFunction(
    () => document.querySelector(".card")?.textContent?.includes("persists its progress"),
    undefined,
    { timeout: 15000 },
  );
  check(true, "the thread is still there after the page reloads");

  // Folding cards.
  const shows = (selector: string) => panel.isVisible(selector);
  await panel.click(`${card} .chevron`);
  check(
    (await panel.$(`${card}.collapsed`)) !== null &&
      !(await shows(`${card} .body`)) &&
      (await shows(`${card} .summary`)),
    "a card's chevron folds it to its quote and the start of its first comment",
  );
  await panel.click(`${card} .chevron`);
  check(
    (await panel.$(`${card}.collapsed`)) === null && (await shows(`${card} .body`)),
    "the chevron unfolds it again",
  );
  await panel.click("#fold");
  check((await panel.$(`${card}.collapsed`)) !== null, "the fold-all icon folds every card");
  await panel.click(`${card} .summary`);
  check((await panel.$(`${card}.collapsed`)) === null, "a click on a folded card unfolds it");

  // Comment on an image saves it in the state dir for the agent.
  await comment("#table", "What does this table say?");
  await panel.waitForFunction(
    () =>
      document.querySelectorAll(".card").length === 2 &&
      !document.querySelector('.card textarea[placeholder="Comment"]:not([hidden])'),
    undefined,
    { timeout: 15000 },
  );
  const imageThread = JSON.parse(threads(["show", URL, "--json"])).threads.find(
    (t: { comments: { body: string }[] }) => t.comments[0]?.body.includes("this table"),
  );
  check(
    imageThread?.lineText === "> Image: A table" &&
      fs.readFileSync(imageThread.context.image_path).equals(PNG),
    "a comment on an image saves the image for the agent",
  );

  // A comment sent to a session, with no agent listening.
  await panel.waitForFunction(
    () => document.getElementById("listening")?.dataset.tip === "No agent is listening",
    undefined,
    { timeout: 15000 },
  );
  await page.bringToFront();
  await page.click("#first", { modifiers: ["Alt"] });
  const draft = '.card:has(textarea[placeholder="Comment"])';
  await panel.waitForSelector(`${draft} .target`);
  check(
    (await panel.textContent(`${draft} .target`)) === "No session",
    "a new comment says it goes to no session",
  );
  await panel.click(`${draft} .target`);
  await panel.waitForSelector("#chooser .row", { timeout: 15000 });
  check(
    (await panel.textContent("#chooser .row.selected")) === "/work/parser/work/parser",
    "the worktrees that have sessions are listed first",
  );
  await panel.keyboard.press("Enter");
  await panel.waitForSelector("#chooser .row:nth-child(2)");
  await panel.keyboard.type("bot");
  check(
    (await panel.textContent("#chooser .row.selected")) === "New bot session",
    "with an agent's name typed, its new session is selected",
  );
  await panel.keyboard.press("Enter");
  check(
    (await panel.textContent(`${draft} .target`)) === "New bot session · /work/parser",
    "a new session is in the worktree chosen",
  );
  await panel.click(`${draft} .target`);
  await panel.keyboard.press("Enter");
  await panel.keyboard.type("parser");
  await panel.keyboard.press("Enter");
  check(
    (await panel.textContent(`${draft} .target`)) === "Fix the parser · /work/parser",
    "the session chosen is shown with its directory",
  );
  await panel.click(`${draft} textarea`);
  await panel.keyboard.type("Overrated by whom?");
  await panel.keyboard.press("Enter");
  const asked = '.card:has-text("Overrated by whom?")';
  await panel.waitForSelector(`${asked} strong:text("fine")`, { timeout: 15000 });
  check(
    (await panel.textContent(`${asked} .target`)) === "Fix the parser · /work/parser" &&
      (await panel.$(`${asked}.pulsing`)) === null,
    "its reply is in the thread, which shows the session",
  );
  const log = fs.readFileSync(`${tmp}/agent-log`, "utf8");
  check(
    log.includes('"session": "abc"') && log.includes("Overrated by whom?"),
    "the session was sent the comment",
  );

  // Comment directly on a GitHub issue with no local markdown or repo setup.
  const issueUrl = "https://github.com/dandavison/delta-maintenance/issues/26";
  const issueHtml = `<!doctype html><html><head><title>Issue 26</title></head><body>
  <h1>Issue 26</h1>
  <p id="issue-p">GitHub issue paragraph.</p>
  </body></html>`;
  await page.route(issueUrl, (route) =>
    route.fulfill({ contentType: "text/html", body: issueHtml }),
  );
  await page.goto(issueUrl);
  await panel.waitForFunction(() => document.querySelectorAll(".card").length === 0, undefined, {
    timeout: 15000,
  });
  const issueListened = await comment("#issue-p", "Discuss this issue");
  await panel.waitForFunction(
    () => document.querySelector(".card")?.textContent?.includes("Discuss this issue"),
    undefined,
    { timeout: 15000 },
  );
  check(
    issueListened.includes("Discuss this issue") && issueListened.includes(issueUrl),
    "a GitHub issue comment is delivered directly to threads listen",
  );
} finally {
  await context.close();
  fs.rmSync(tmp, { recursive: true, force: true });
}
finish();
